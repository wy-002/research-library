"""Register project-local skills without changing PowerShell execution policy."""

import os
from pathlib import Path


def install(root, home):
    dest = home / "skills"
    links = []
    for name in ("research-library", "paper-download"):
        src = (root / "skills" / name).resolve(strict=True)
        if not (src / "SKILL.md").is_file():
            raise FileNotFoundError(src / "SKILL.md")
        link = dest / name
        if os.path.lexists(link):
            if link.resolve() != src:
                raise FileExistsError(f"已有其他目标，保留原目录 {link}")
        else:
            links.append((src, link))
    dest.mkdir(parents=True, exist_ok=True)
    for src, link in links:
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(src), str(link))
        else:
            link.symlink_to(src, target_is_directory=True)
        if link.resolve(strict=True) != src:
            raise OSError(f"技能链接校验失败 {link}")
    print(f"两个技能均已就绪 {dest}")


if __name__ == "__main__":
    install(
        Path(__file__).resolve().parents[2],
        Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve(),
    )
