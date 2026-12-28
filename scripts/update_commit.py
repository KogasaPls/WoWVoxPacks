"""Describe an automatic update using its rendered addon changes."""

import argparse
import re
import secrets
from pathlib import Path

from release_notes import ADDONS, OUTPUT_ROOTS, git, packaged_addons, registered_callouts


PENDING_SPELLS = "bigwigs-voice-pending-spells.txt"
VOICE_VERSION = "bigwigs-voice-version.txt"


def callout_list(names: list[str]) -> str:
    displayed = ", ".join(" ".join(name.split()) for name in names[:3])
    if len(names) > 3:
        displayed += f" and {len(names) - 3} more"
    return f"{displayed} callout{'s' if len(names) != 1 else ''}"


def committed(name: str, repository: Path) -> str:
    """The file at HEAD, or nothing when HEAD has no such file."""
    if not git("ls-tree", "--name-only", "HEAD", "--", name, repository=repository):
        return ""
    return git("show", f"HEAD:{name}", repository=repository)


def pending_spell_changes(repository: Path, recordings: set[str], replaced: set[str],
                          deleted: set[str]) -> dict[str, list[str]]:
    """Names this update added to, renamed in or removed from the pending spells, in file order.

    Only spells whose recording changed count. One BigWigs_Voice caught up on leaves the list but
    still has a recording, perhaps a new one, so only a deleted recording is a removal. One that
    replaced a recording was renamed, even when BigWigs_Voice made the old one.
    """
    path = repository / PENDING_SPELLS
    entry = re.compile(r"^(-?\d+)\t(.+)$", re.MULTILINE)
    before = dict(entry.findall(committed(PENDING_SPELLS, repository)))
    after = dict(entry.findall(path.read_text(encoding="utf-8") if path.is_file() else ""))
    changes = {
        "add": [name for spell, name in after.items() if spell in recordings and spell not in before and spell not in replaced],
        "rename": [name for spell, name in after.items()
                   if spell in recordings and before.get(spell, name if spell not in replaced else "") != name],
        "remove": [name for spell, name in before.items() if spell in deleted and spell not in after],
    }
    return {verb: list(dict.fromkeys(names)) for verb, names in changes.items() if names}


def describe(
    repository: Path, bigwigs_version: str, game_version: str, forever_version: str = ""
) -> tuple[str, list[str], list[str]]:
    """The subject, then every callout the rendered packs added and removed."""
    tracked_paths = git("diff", "--name-only", "HEAD", "--", *OUTPUT_ROOTS, repository=repository)
    paths = tracked_paths + git(
        "ls-files",
        "--others",
        "--exclude-standard",
        "--",
        *OUTPUT_ROOTS,
        repository=repository,
    )
    changed_paths = paths.splitlines()
    affected = packaged_addons(changed_paths)
    ability_paths = [Path(path) for path in changed_paths
                     if path.endswith(".ogg") and "bigwigs_voice" in packaged_addons([path])]
    ability_recordings = {path.stem for path in ability_paths}
    deleted = ability_recordings - {path.stem for path in ability_paths if (repository / path).exists()}
    replaced = {Path(path).stem for path in tracked_paths.splitlines()} & ability_recordings - deleted
    scope = next(iter(affected)) if len(affected) == 1 else "packs"
    descriptions = []
    kind = "fix"
    all_added, all_removed = {}, {}
    for addon in sorted(affected):
        details = []
        if addon in {"nsrt", "callouts"}:
            before = registered_callouts("HEAD", repository, addon)
            after = registered_callouts(None, repository, addon)
            added = sorted(after[key] for key in after.keys() - before.keys())
            removed = sorted(before[key] for key in before.keys() - after.keys())
            all_added.update((key, after[key]) for key in after.keys() - before.keys())
            all_removed.update((key, before[key]) for key in before.keys() - after.keys())
            if added:
                kind = "feat"
                details.append(f"add {callout_list(added)}")
            if removed:
                details.append(f"remove {callout_list(removed)}")
        if addon == "bigwigs_voice" and ability_recordings:
            spells = pending_spell_changes(repository, ability_recordings, replaced, deleted)
            if "add" in spells:
                kind = "feat"
            details += [f"{verb} {callout_list(names)}" for verb, names in spells.items()]
            all_added.update((name.casefold(), name) for name in spells.get("add", []))
            all_removed.update((name.casefold(), name) for name in spells.get("remove", []))
            # BigWigs_Voice's version is passed on every run, so only a new one is a sync, or a
            # forced rebuild that picked up its default branch.
            synced = bigwigs_version != committed(VOICE_VERSION, repository).strip()
            if bigwigs_version and (synced or not spells):
                kind = "feat"
                details.append(f"sync ability callouts for BigWigs Voice {bigwigs_version}")
        if details:
            prefix = f"{ADDONS[addon][0]}: " if len(affected) > 1 else ""
            descriptions.append(prefix + "; ".join(details))
    supported = [f"WoW {game_version}"] if game_version else []
    if forever_version:
        supported.append(f"WoW Forever {forever_version}")
    if affected and supported:
        descriptions.append(f"support {' and '.join(supported)}")
    if descriptions:
        text = f"{kind}({scope}): {'; '.join(descriptions)}"
    elif not affected:
        text = "chore(packs): update voice pack build inputs"
    else:
        label = ADDONS[scope][0] if scope != "packs" else "voice pack"
        text = f"chore({scope}): rebuild {label} recordings from tracked settings"
    return text, sorted(all_added.values()), sorted(all_removed.values())


def write_output(path: Path, text: str, added: list[str], removed: list[str]) -> None:
    """Append the subject and both lists in GITHUB_OUTPUT's format, one name per line."""
    lists = {
        "added": [" ".join(name.split()) for name in added],
        "removed": [" ".join(name.split()) for name in removed],
    }
    # The names come from upstream file names, so a fixed delimiter could be ended early by one.
    delimiter = f"CALLOUTS_{secrets.token_hex(16)}"
    with path.open("a", encoding="utf-8") as output:
        output.write(f"subject={text}\n")
        for key, names in lists.items():
            output.write(f"{key}<<{delimiter}\n")
            output.writelines(f"{name}\n" for name in names)
            output.write(f"{delimiter}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repository", type=Path, default=Path.cwd())
    parser.add_argument("--bigwigs-version", default="")
    parser.add_argument("--game-version", default="")
    parser.add_argument("--forever-version", default="")
    parser.add_argument(
        "--output", type=Path, help="also append subject, added and removed to this GITHUB_OUTPUT file"
    )
    args = parser.parse_args()
    text, added, removed = describe(
        args.repository,
        " ".join(args.bigwigs_version.split()),
        " ".join(args.game_version.split()),
        " ".join(args.forever_version.split()),
    )
    print(text)
    if args.output:
        write_output(args.output, text, added, removed)


if __name__ == "__main__":
    main()
