"""Copy both OCP skills into an existing project; leave other skills alone."""

import argparse
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory


def install(project):
    project = project.expanduser().resolve(strict=True)
    if not project.is_dir():
        raise ValueError(f"Not a project directory: {project}")
    source = Path(__file__).resolve().parents[1]
    pending = []
    for client in (".claude", ".opencode"):
        relative = Path(client, "skills", "ocp-team", "SKILL.md")
        content = (source / relative).read_bytes()
        target = project / relative
        if target.resolve() != target:
            raise ValueError(f"Refusing to follow a symlink: {target}")
        if target.exists():
            if target.read_bytes() != content:
                raise ValueError(f"Local skill differs; compare with {source / relative} before replacing {target}")
        else:
            pending.append((target, content))
    for target, content in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        # Either client may bootstrap the project. Publish only a complete file
        # and never overwrite a skill installed or edited in the meantime.
        with TemporaryDirectory(dir=target.parent) as scratch:
            staged = Path(scratch) / "SKILL.md"
            staged.write_bytes(content)
            try:
                os.link(staged, target)
            except FileExistsError:
                if target.is_symlink() or target.read_bytes() != content:
                    raise ValueError(f"Local skill changed during installation: {target}")
    print(f"Claude Code and OpenCode skills ready in {project}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project", type=Path, help="existing project directory")
    try:
        install(parser.parse_args().project)
    except (OSError, ValueError) as error:
        sys.exit(str(error))
