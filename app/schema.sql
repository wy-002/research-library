CREATE TABLE IF NOT EXISTS profiles(
 rid INTEGER PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE,
 stage TEXT DEFAULT '未记录', stars INTEGER DEFAULT 0, topics TEXT DEFAULT '', project TEXT DEFAULT '',
 ai TEXT DEFAULT '未整理', fingerprint TEXT DEFAULT '', notehash TEXT DEFAULT '', task TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS history(
 id INTEGER PRIMARY KEY, rid INTEGER REFERENCES records(id) ON DELETE SET NULL,
 kind TEXT, at TEXT, actor TEXT, detail TEXT DEFAULT '', seconds INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS history_dates ON history(at,rid);
CREATE TABLE IF NOT EXISTS running(
 singleton INTEGER PRIMARY KEY CHECK(singleton=1),rid INTEGER REFERENCES records(id) ON DELETE CASCADE,started TEXT);
CREATE TABLE IF NOT EXISTS figures(
 id INTEGER PRIMARY KEY,rid INTEGER REFERENCES records(id) ON DELETE CASCADE,
 label TEXT, title TEXT, file TEXT, body TEXT, seq INTEGER, UNIQUE(rid,label));
CREATE TABLE IF NOT EXISTS ideas(
 id INTEGER PRIMARY KEY,rid INTEGER REFERENCES records(id) ON DELETE SET NULL,
 text TEXT, state TEXT DEFAULT '待验证', at TEXT);
CREATE TABLE IF NOT EXISTS pages(
 rid INTEGER REFERENCES records(id) ON DELETE CASCADE, num INTEGER, text TEXT,PRIMARY KEY(rid,num));
CREATE TABLE IF NOT EXISTS evidence(
 id INTEGER PRIMARY KEY,rid INTEGER REFERENCES records(id) ON DELETE CASCADE, page INTEGER,
 claim TEXT, method TEXT, conditions TEXT, result TEXT, limits TEXT, source TEXT, at TEXT, fingerprint TEXT);
CREATE TABLE IF NOT EXISTS outputs(
 id INTEGER PRIMARY KEY,kind TEXT,title TEXT,path TEXT UNIQUE,at TEXT,params TEXT);
CREATE TABLE IF NOT EXISTS projects(id INTEGER PRIMARY KEY, name TEXT UNIQUE, goal TEXT);
CREATE TABLE IF NOT EXISTS relations(id INTEGER PRIMARY KEY,project_id INTEGER REFERENCES projects(id),rid INTEGER REFERENCES records(id),kind TEXT,uri TEXT);
CREATE TABLE IF NOT EXISTS citation_history(rid INTEGER REFERENCES records(id) ON DELETE CASCADE,at TEXT,value INTEGER);
CREATE TRIGGER IF NOT EXISTS cite AFTER UPDATE OF citations ON records WHEN NEW.citations IS NOT OLD.citations BEGIN
 INSERT INTO citation_history VALUES(NEW.id,datetime('now','localtime'),NEW.citations);
END;
CREATE TRIGGER IF NOT EXISTS collect AFTER INSERT ON records BEGIN
 INSERT OR IGNORE INTO profiles(rid,stage) VALUES(NEW.id,'未读');
 INSERT INTO history(rid,kind,at,actor) VALUES(NEW.id,'收录',coalesce(nullif(NEW.added_at,''),datetime('now','localtime')),'系统');
 INSERT INTO history(rid,kind,at,actor) SELECT NEW.id,'下载',NEW.downloaded_at,'系统' WHERE NEW.downloaded_at>'';
END;
CREATE TRIGGER IF NOT EXISTS download_time AFTER UPDATE OF downloaded_at ON records
 WHEN coalesce(OLD.downloaded_at,'')='' AND NEW.downloaded_at>'' BEGIN
 INSERT INTO history(rid,kind,at,actor) VALUES(NEW.id,'下载',NEW.downloaded_at,'系统');
END;
INSERT OR IGNORE INTO profiles(rid) SELECT id FROM records;
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);
BEGIN IMMEDIATE;
INSERT INTO history(rid,kind,at,actor) SELECT id,'收录',added_at,'迁移' FROM records WHERE added_at>'' AND NOT EXISTS(SELECT 1 FROM meta WHERE key='seed');
INSERT INTO history(rid,kind,at,actor) SELECT id,'下载',downloaded_at,'迁移' FROM records WHERE downloaded_at>'' AND NOT EXISTS(SELECT 1 FROM meta WHERE key='seed');
INSERT OR IGNORE INTO meta VALUES('seed','1');
COMMIT;

CREATE TRIGGER IF NOT EXISTS invalidate_index AFTER UPDATE OF pdf_path ON records
 WHEN NEW.pdf_path IS NOT OLD.pdf_path BEGIN
 DELETE FROM pages WHERE rid=NEW.id;
 UPDATE profiles SET fingerprint='' WHERE rid=NEW.id;
END;
CREATE TABLE IF NOT EXISTS checks(id INTEGER PRIMARY KEY,at TEXT NOT NULL,source TEXT NOT NULL,payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decisions(id INTEGER PRIMARY KEY,run_id INTEGER REFERENCES checks(id),number INTEGER,at TEXT,detail TEXT);
CREATE TABLE IF NOT EXISTS audit_runs(id INTEGER PRIMARY KEY, doc TEXT, version TEXT, sources TEXT, at TEXT, path TEXT);
CREATE TABLE IF NOT EXISTS audit_items(run INTEGER REFERENCES audit_runs(id),line INTEGER,payload TEXT,PRIMARY KEY(run,line));
CREATE TABLE IF NOT EXISTS audit_log(id INTEGER PRIMARY KEY,run INTEGER,line INTEGER,actor TEXT,at TEXT,payload TEXT,FOREIGN KEY(run,line) REFERENCES audit_items(run,line));

CREATE TABLE IF NOT EXISTS figure_catalog(
 rid INTEGER PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE, payload TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS figure_catalog_history(
 id INTEGER PRIMARY KEY,rid INTEGER REFERENCES records(id) ON DELETE CASCADE,at TEXT,payload TEXT NOT NULL);

-- RKS 4: additive tables; references restrict deletion of sourced records.
CREATE INDEX IF NOT EXISTS ut_lookup ON records(wos_id);
CREATE TABLE IF NOT EXISTS batches(id INTEGER PRIMARY KEY,hash TEXT UNIQUE,file TEXT,at TEXT,query TEXT DEFAULT '',total INTEGER);
CREATE TABLE IF NOT EXISTS intake(batch INTEGER REFERENCES batches,id INTEGER,rid INTEGER REFERENCES records,state TEXT,raw TEXT,PRIMARY KEY(batch,id));
CREATE INDEX IF NOT EXISTS imported ON intake(rid);
CREATE TABLE IF NOT EXISTS metrics(rid INTEGER REFERENCES records,source TEXT,at TEXT,value INTEGER,origin TEXT,PRIMARY KEY(rid,source,origin));
CREATE TABLE IF NOT EXISTS cards(rid INTEGER PRIMARY KEY REFERENCES records,fields TEXT DEFAULT '{}',at TEXT,snapshot TEXT);
CREATE TABLE IF NOT EXISTS units(id INTEGER PRIMARY KEY,kind TEXT,body TEXT,origin TEXT,conditions TEXT,state TEXT,at TEXT);
CREATE TABLE IF NOT EXISTS proofs(id INTEGER PRIMARY KEY,rid INTEGER REFERENCES records,page INTEGER,marker TEXT,quote TEXT,claim TEXT,origin TEXT,version TEXT,run INTEGER REFERENCES audit_runs,ref TEXT UNIQUE,at TEXT);
CREATE TABLE IF NOT EXISTS edges(id INTEGER PRIMARY KEY,uid INTEGER REFERENCES units,rid INTEGER REFERENCES records,pid INTEGER REFERENCES proofs,target INTEGER REFERENCES units,relation TEXT,reason TEXT,at TEXT,CHECK((rid IS NOT NULL)+(pid IS NOT NULL)+(target IS NOT NULL)=1));
CREATE TABLE IF NOT EXISTS judgments(id INTEGER PRIMARY KEY,uid INTEGER REFERENCES units,pid INTEGER REFERENCES proofs,level TEXT,verdict TEXT,actor TEXT,version TEXT,reason TEXT,at TEXT,CHECK((uid IS NOT NULL)+(pid IS NOT NULL)=1));
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,kind TEXT,at TEXT,state TEXT,details TEXT);
CREATE TABLE IF NOT EXISTS inbox_log(file TEXT PRIMARY KEY,signature TEXT,result TEXT);
INSERT OR IGNORE INTO meta VALUES('rks_schema','4');


CREATE TABLE IF NOT EXISTS field_history(id INTEGER PRIMARY KEY,rid INTEGER REFERENCES cards,field TEXT,before TEXT,value TEXT,origin TEXT,basis TEXT,at TEXT);
CREATE TABLE IF NOT EXISTS unit_history(id INTEGER PRIMARY KEY,uid INTEGER REFERENCES units,previous TEXT,at TEXT);
CREATE INDEX IF NOT EXISTS history_by_paper ON history(rid);
CREATE INDEX IF NOT EXISTS metric_time ON metrics(rid,source,at DESC);

CREATE TABLE IF NOT EXISTS audit_peer(
 id INTEGER PRIMARY KEY, run INTEGER NOT NULL, line INTEGER NOT NULL,
 reviewer TEXT NOT NULL, at TEXT NOT NULL, payload TEXT NOT NULL,
 UNIQUE(run,line), FOREIGN KEY(run,line) REFERENCES audit_items(run,line)
);
CREATE INDEX IF NOT EXISTS audit_log_by_run ON audit_log(run,line,id);

-- Journal-level ranking snapshots. Records keep personal data; rankings stay replaceable.
CREATE TABLE IF NOT EXISTS journals(
 journal_key TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL,
 issn TEXT DEFAULT '', eissn TEXT DEFAULT '', created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS journal_rankings(
 id INTEGER PRIMARY KEY, journal_key TEXT NOT NULL REFERENCES journals(journal_key) ON DELETE CASCADE,
 system TEXT NOT NULL CHECK(system IN ('JCR','CAS','XR')), edition TEXT NOT NULL,
 category_type TEXT NOT NULL DEFAULT '', category TEXT NOT NULL DEFAULT '',
 zone TEXT NOT NULL, top INTEGER DEFAULT 0, warning TEXT DEFAULT '',
 source TEXT NOT NULL, imported_at TEXT,
 UNIQUE(journal_key,system,edition,category_type,category,source,zone));
CREATE INDEX IF NOT EXISTS journal_rankings_lookup ON journal_rankings(system,edition,journal_key);
CREATE TABLE IF NOT EXISTS journal_rank_sources(
 id INTEGER PRIMARY KEY, system TEXT NOT NULL, source TEXT NOT NULL, edition TEXT NOT NULL,
 url TEXT DEFAULT '', sha256 TEXT NOT NULL, imported_at TEXT, rows INTEGER DEFAULT 0,
 notes TEXT DEFAULT '', source_type TEXT DEFAULT 'public_snapshot', last_checked_at TEXT DEFAULT '',
 UNIQUE(system,source,edition));
CREATE TABLE IF NOT EXISTS journal_identifiers(
 journal_key TEXT NOT NULL REFERENCES journals(journal_key) ON DELETE CASCADE,
 id_type TEXT NOT NULL CHECK(id_type IN ('ISSN','EISSN','ISSN-L','OPENALEX')),
 normalized TEXT NOT NULL, raw TEXT DEFAULT '', is_valid INTEGER DEFAULT 1,
 is_primary INTEGER DEFAULT 0, source TEXT DEFAULT 'ShowJCR', created_at TEXT,
 PRIMARY KEY(journal_key,id_type,normalized));
CREATE INDEX IF NOT EXISTS journal_identifiers_lookup ON journal_identifiers(normalized);
CREATE TABLE IF NOT EXISTS journal_names(
 journal_key TEXT NOT NULL REFERENCES journals(journal_key) ON DELETE CASCADE,
 name TEXT NOT NULL, name_key TEXT NOT NULL, name_type TEXT DEFAULT 'primary',
 source TEXT DEFAULT '', created_at TEXT,
 PRIMARY KEY(journal_key,name_key));
CREATE TABLE IF NOT EXISTS record_journal_links(
 record_id INTEGER PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE,
 journal_key TEXT REFERENCES journals(journal_key) ON DELETE SET NULL,
 status TEXT NOT NULL CHECK(status IN ('matched','ambiguous','unmatched')),
 method TEXT DEFAULT '', identifier TEXT DEFAULT '', evidence TEXT DEFAULT '',
 generated_at TEXT);
CREATE INDEX IF NOT EXISTS record_journal_links_journal ON record_journal_links(journal_key);
CREATE TABLE IF NOT EXISTS journal_ranking_facts(
 journal_key TEXT NOT NULL REFERENCES journals(journal_key) ON DELETE CASCADE,
 system TEXT NOT NULL CHECK(system IN ('JCR','CAS','XR')), edition TEXT NOT NULL,
 category_type TEXT NOT NULL, category TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('confirmed','none','pending')),
 zone TEXT NOT NULL DEFAULT '', top INTEGER DEFAULT 0, warning TEXT DEFAULT '',
 basis TEXT DEFAULT '', observation_count INTEGER DEFAULT 0, updated_at TEXT,
 PRIMARY KEY(journal_key,system,edition,category_type,category));
CREATE INDEX IF NOT EXISTS journal_ranking_facts_lookup
 ON journal_ranking_facts(system,edition,journal_key);
CREATE TABLE IF NOT EXISTS journal_ranking_summary(
 journal_key TEXT NOT NULL REFERENCES journals(journal_key) ON DELETE CASCADE,
 system TEXT NOT NULL CHECK(system IN ('JCR','CAS','XR')), edition TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('confirmed','none','pending')),
 zone TEXT NOT NULL DEFAULT '', top INTEGER DEFAULT 0, warning TEXT DEFAULT '',
 details TEXT NOT NULL DEFAULT '[]', updated_at TEXT,
 PRIMARY KEY(journal_key,system,edition));
CREATE INDEX IF NOT EXISTS journal_ranking_summary_lookup
 ON journal_ranking_summary(system,edition,journal_key);
CREATE TABLE IF NOT EXISTS journal_sync_runs(
 id INTEGER PRIMARY KEY, kind TEXT NOT NULL, started_at TEXT, finished_at TEXT,
 status TEXT NOT NULL DEFAULT '', errors TEXT DEFAULT '', summary TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS audit_doc_runs ON audit_runs(doc,id);

-- 4.1: incremental queue. Installing the schema never enqueues old records.
CREATE TABLE IF NOT EXISTS download_tasks(
 rid INTEGER PRIMARY KEY REFERENCES records(id) ON DELETE CASCADE,
 doi TEXT NOT NULL, batch TEXT NOT NULL, state TEXT NOT NULL, priority INTEGER DEFAULT 2,
 due INTEGER DEFAULT 0, token TEXT DEFAULT '', updated INTEGER DEFAULT 0,
 reason TEXT DEFAULT '', tries INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS downloads_due ON download_tasks(state,due,priority);
CREATE TABLE IF NOT EXISTS download_attempts(
 id INTEGER PRIMARY KEY, rid INTEGER REFERENCES records(id) ON DELETE CASCADE,
 doi TEXT, source TEXT, at INTEGER, result TEXT, prefix TEXT);
CREATE INDEX IF NOT EXISTS downloads_history ON download_attempts(rid,at);
CREATE INDEX IF NOT EXISTS downloads_stats ON download_attempts(prefix,source,result);
CREATE TABLE IF NOT EXISTS download_files(
 sha TEXT PRIMARY KEY, rid INTEGER REFERENCES records(id) ON DELETE CASCADE,
 doi TEXT, source TEXT, version TEXT, path TEXT, at INTEGER);
CREATE TABLE IF NOT EXISTS download_sources(
 host TEXT PRIMARY KEY, until_at INTEGER DEFAULT 0, reason TEXT DEFAULT '');
CREATE TRIGGER IF NOT EXISTS download_new AFTER INSERT ON records
WHEN coalesce(new.pdf_path,'')=''
BEGIN
 INSERT INTO download_tasks(rid,doi,batch,state,updated)
 VALUES(new.id,coalesce(new.doi_key,''),'新增 '||date('now','localtime'),
 CASE WHEN coalesce(new.doi_key,'')='' THEN 'no_doi' ELSE 'queued' END,unixepoch());
END;
CREATE TRIGGER IF NOT EXISTS download_changed AFTER UPDATE OF doi_key ON records
WHEN coalesce(new.doi_key,'')<>coalesce(old.doi_key,'')
BEGIN
 DELETE FROM download_tasks WHERE rid=new.id;
 INSERT INTO download_tasks(rid,doi,batch,state,updated,reason)
 VALUES(new.id,coalesce(new.doi_key,''),'更正 '||date('now','localtime'),
 CASE WHEN coalesce(new.pdf_path,'')<>'' THEN 'review'
 WHEN coalesce(new.doi_key,'')='' THEN 'no_doi' ELSE 'queued' END,unixepoch(),
 CASE WHEN coalesce(new.pdf_path,'')<>'' THEN 'DOI 已变更，请核对现有文件' ELSE '' END);
END;
DROP TRIGGER IF EXISTS download_linked;
CREATE TRIGGER IF NOT EXISTS download_linked AFTER UPDATE OF pdf_path ON records
WHEN coalesce(new.pdf_path,'')<>coalesce(old.pdf_path,'')
BEGIN
 UPDATE download_tasks SET state=CASE WHEN coalesce(new.pdf_path,'')='' THEN 'review' ELSE 'done' END,
 reason=CASE WHEN coalesce(new.pdf_path,'')='' THEN '关联已解除' ELSE '本地已关联' END,
 token='',due=0,updated=unixepoch() WHERE rid=new.id;
END;

-- Retire the removed Sci-Hub permission and automatic-fallback state.
DROP TRIGGER IF EXISTS download_single_clear;
DROP TABLE IF EXISTS download_single;
DROP TRIGGER IF EXISTS fallback_enroll;
DROP TRIGGER IF EXISTS fallback_clear;
DROP TABLE IF EXISTS download_fallback;
DELETE FROM meta WHERE key='dl_fallback';

CREATE TABLE IF NOT EXISTS download_candidates(
 rid INTEGER NOT NULL REFERENCES records(id) ON DELETE CASCADE,
 doi TEXT NOT NULL,url TEXT NOT NULL,version TEXT NOT NULL,
 license TEXT,reason TEXT,at INTEGER NOT NULL,
 PRIMARY KEY(rid,doi,url,version)
);
