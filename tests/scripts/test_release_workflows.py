import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


def job(workflow: str, name: str) -> str:
    """One job's YAML, from its key to the next job's key."""
    match = re.search(rf"(?ms)^  {re.escape(name)}:\n(.*?)(?=^  [\w-]+:\n|\Z)", workflow)
    assert match, f"no job {name}"
    return match.group(1)


def step(job_text: str, name: str) -> str:
    """One step's YAML, from its name to the next step."""
    return job_text.split(f"- name: {name}\n", 1)[1].split("\n      - ", 1)[0]


def run_block(step_text: str) -> str:
    """A step's `run: |` script, dedented as the runner sees it."""
    return textwrap.dedent(step_text.split("run: |\n", 1)[1])


def run_script(script: str, directory: Path, fake_gh: str, **environment: str):
    """Run a workflow script under `bash -e` with a stub gh first on PATH."""
    bin_directory = directory / "bin"
    bin_directory.mkdir(exist_ok=True)
    gh = bin_directory / "gh"
    gh.write_text("#!/bin/bash\n" + fake_gh, encoding="utf-8")
    gh.chmod(0o755)
    (directory / "script.sh").write_text(script, encoding="utf-8")
    return subprocess.run(
        ["bash", "-e", "script.sh"], cwd=directory, capture_output=True, text=True,
        env={**os.environ, "PATH": f"{bin_directory}:{os.environ['PATH']}", **environment},
    )


def checkout_steps(workflow: str) -> list[str]:
    """The complete YAML mapping for each checkout step."""
    return [
        step
        for step in re.split(r"(?m)(?=^      - )", workflow)
        if "uses: actions/checkout@v7" in step
    ]


spec = importlib.util.spec_from_file_location(
    "game_versions", REPOSITORY_ROOT / "scripts" / "game_versions.py"
)
game_versions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(game_versions)

spec = importlib.util.spec_from_file_location(
    "update_gate", REPOSITORY_ROOT / "scripts" / "update_gate.py"
)
update_gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(update_gate)


class ReleaseWorkflowTests(unittest.TestCase):
    def test_curseforge_publish_has_one_automatic_release_path(self):
        """create-release calls the publisher; no event may reach it a second way.

        A release the workflow's own GITHUB_TOKEN creates emits no `release` event, so both
        v12.1.0-r1 and -r2 published to GitHub and never reached CurseForge while every job
        reported success. The call is the path; an event trigger alongside it would publish
        the same tag twice.
        """
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")
        release_creator = (
            REPOSITORY_ROOT / ".github/workflows/create-release.yml"
        ).read_text(encoding="utf-8")

        self.assertIn("\n  workflow_call:", publisher)
        self.assertNotIn("\n  release:", publisher)
        self.assertNotIn("\n  workflow_run:", publisher)
        self.assertIn(
            "uses: ./.github/workflows/publish-to-curseforge.yml", release_creator
        )
        self.assertIn("needs: create-release", release_creator)
        self.assertIn("secrets: inherit", release_creator)
        self.assertIn(
            "release_tag: ${{ needs.create-release.outputs.release_tag }}",
            release_creator,
        )
        # The action takes a token input; env.GITHUB_TOKEN leaves it on the default one.
        self.assertIn("token: ${{ secrets.WORKFLOW_RELEASE_PAT }}", release_creator)
        self.assertNotIn(
            "GITHUB_TOKEN: ${{ secrets.WORKFLOW_RELEASE_PAT }}", release_creator
        )

    def test_the_version_in_every_toc_is_the_version_the_tag_is_built_from(self):
        """The toc names a patch, and create-release names the tag after the same one.

        BigWigs_Voice numbers its own re-releases inside a patch (v12.1.0, then v12.1.0.1),
        so the version it tracks is not one of ours to advertise. Interfaces is what the
        addons say they support, and the tag is built from the highest of them.
        """
        settings = REPOSITORY_ROOT / "appsettings.json"
        declared = json.loads(settings.read_text(encoding="utf-8"))["AddOn"]["Version"]

        self.assertEqual(declared, game_versions.game_versions(settings)[-1])

    def test_neither_the_tag_nor_the_upload_carries_an_upstream_release_number(self):
        """BigWigs_Voice numbers its own re-releases inside a patch: v12.1.0, then v12.1.0.1.

        WoW never shipped a 12.1.0.1, so CurseForge cannot resolve it and players cannot
        match it. Both the tag and the upload have to name a patch the addons declare.
        """
        release_creator = (
            REPOSITORY_ROOT / ".github/workflows/create-release.yml"
        ).read_text(encoding="utf-8")
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")

        self.assertIn(
            'base="v$(python scripts/game_versions.py --settings appsettings.json --highest)"',
            release_creator,
        )
        self.assertNotIn("base=$(cat bigwigs-voice-version.txt)", release_creator)
        # The revision comes from what has shipped. A counter file has nothing to reset it
        # when the game version moves, and it refills holes left by a deleted release.
        self.assertIn('for tag in $(git tag -l "${base}-r*")', release_creator)
        self.assertNotIn("release-revision.txt", release_creator)
        self.assertIn(
            "python scripts/game_versions.py --settings release-appsettings.json", publisher
        )
        self.assertIn(
            "GAME_VERSIONS: ${{ steps.game-versions.outputs.game_versions }}", publisher
        )
        self.assertIn(
            "RETAIL_GAME_VERSION_IDS: ${{ needs.plan-release.outputs.game_version_ids }}", publisher
        )

    def test_the_builder_and_the_updater_agree_on_how_far_a_pack_may_shrink(self):
        """Both refuse a collapsed vocabulary, and the builder runs second.

        If the builder draws its line ahead of the workflow's, an update the workflow accepts
        fails the sync job instead, taking every other pack's update down with it.
        """
        updater = (
            REPOSITORY_ROOT / ".github/workflows/update.yml"
        ).read_text(encoding="utf-8")
        manifest = (
            REPOSITORY_ROOT / "src/WoWVoxPack.Core/TTS/SoundFileManifest.cs"
        ).read_text(encoding="utf-8")

        self.assertIn('"${new_count}" -lt $(( old_count / 2 ))', updater)
        self.assertIn("(_recordingsByFileName.Count + 1) / 2", manifest)

    def test_every_nsrt_vocabulary_the_builder_reads_stays_current(self):
        """Each generated vocabulary flows through the update PR; only the last is hand-owned.

        The alert-text vocabulary once had no automated path into the repo: the coverage
        report was advisory only, and the "Waves" alert shipped unspoken for two weeks. A
        vocabulary the builder reads must be regenerated and committed by the updater unless
        it is the hand-enumerated composed-string file.
        """
        source = (
            REPOSITORY_ROOT
            / "src/WoWVoxPack.AddOns.Callouts/NorthernSkyRaidToolsVocabulary.cs"
        ).read_text(encoding="utf-8")
        names = re.findall(r'"(nsrt-[\w-]+\.txt)"', source)
        self.assertEqual(
            [
                "nsrt-vocabulary.txt",
                "nsrt-alert-vocabulary.txt",
                "nsrt-extra-vocabulary.txt",
                "nsrt-note-vocabulary.txt",
            ],
            names,
        )

        updater = (
            REPOSITORY_ROOT / ".github/workflows/update.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("add-paths: |", updater)
        add_paths = updater.split("add-paths: |", 1)[1].split("sign-commits:", 1)[0]
        for name in names:
            self.assertTrue((REPOSITORY_ROOT / name).is_file(), name)
        for generated in names[:-2]:
            new_name = generated.replace(".txt", ".new")
            self.assertIn(f"mv {new_name} {generated}", updater)
            self.assertIn(generated, add_paths)
        for handwritten in names[-2:]:
            self.assertNotIn(handwritten, add_paths)
            self.assertIn(f"--vocabulary {handwritten}", updater)

    def test_spells_bigwigs_announces_first_reach_the_update_pull_request(self):
        """BigWigs_Voice syncs rarely, and nothing used to compare it with what BigWigs announces.

        The pending list was filled in by hand for one boss, and three mythic Ula'tek abilities
        went unvoiced from September to December.
        """
        updater = (
            REPOSITORY_ROOT / ".github/workflows/update.yml"
        ).read_text(encoding="utf-8")
        check = job(updater, "check-bigwigs-spells")
        self.assertIn("python3 scripts/generate_bigwigs_pending_spells.py", check)
        self.assertIn("path: bigwigs-voice-pending-spells.new", check)
        self.assertIn('--build "$build" --tracked bigwigs-voice-pending-spells.txt', check)
        self.assertIn("--wildcards '*/Tools/*'", check)
        self.assertIn('"https://wago.tools/db2/SpellName/csv?build=${build}"', check)
        self.assertIn("-o spell-names.csv || : > spell-names.csv", check)
        self.assertIn("--names spell-names.csv ", check)
        for repository, directory in (("BigWigs", "bigwigs-src"), ("LittleWigs", "littlewigs-src")):
            self.assertIn(f"https://github.com/BigWigsMods/{repository}/archive/HEAD.tar.gz", check)
            self.assertIn(f"--{repository.lower()} {directory} ", check)
        self.assertIn("if: steps.compare-spells.outputs.needs_update == 'true'", step(check, "Upload the new spells"))
        self.assertIn("needs_update: ${{ steps.compare-spells.outputs.needs_update == 'true'"
                      " && steps.upload-spells.outcome == 'success' }}", check)

        build = job(updater, "create-pull-request")
        header = build.split("\n    steps:", 1)[0]
        artifact = "name: bigwigs-pending-spells\n"
        self.assertIn(artifact, step(check, "Upload the new spells"))
        self.assertIn(artifact, step(build, "Download the new spells") + "\n")
        condition = "if: ${{ needs.check-bigwigs-spells.outputs.needs_update == 'true' }}"
        self.assertIn("needs.check-bigwigs-spells.outputs.needs_update == 'true'", header)
        self.assertIn(condition, step(build, "Download the new spells"))
        self.assertIn(condition, step(build, "Apply the new spells"))
        self.assertIn("run: mv bigwigs-voice-pending-spells.new bigwigs-voice-pending-spells.txt",
                      step(build, "Apply the new spells"))
        self.assertLess(build.index("- name: Apply the new spells"), build.index("- name: Plan the build"))
        add_paths = build.split("add-paths: |", 1)[1].split("sign-commits:", 1)[0]
        self.assertIn("bigwigs-voice-pending-spells.txt", add_paths)

    def test_a_new_live_build_reaches_the_update_pull_request(self):
        """The settings and the TOCs must land together, or every later run rebuilds for nothing.

        A PR carrying the regenerated TOCs without appsettings.json would release under the
        old interfaces' tag and game versions, and the next run would detect the same build
        again.
        """
        updater = (
            REPOSITORY_ROOT / ".github/workflows/update.yml"
        ).read_text(encoding="utf-8")
        pull_request_job = updater.split("\n  create-pull-request:", 1)[1]
        header = pull_request_job.split("\n    steps:", 1)[0]

        self.assertIn("check-live-build", header.split("needs:", 1)[1].split("\n", 1)[0])
        self.assertIn("needs.check-live-build.outputs.needs_update == 'true'", header)

        follow_step = pull_request_job.split("- name: Follow the live build", 1)[1].split(
            "\n      - ", 1
        )[0]
        self.assertIn("if: ${{ needs.check-live-build.outputs.game_version != '' }}", follow_step)
        self.assertIn("LIVE_BUILD: ${{ needs.check-live-build.outputs.build }}", follow_step)
        self.assertIn('--settings appsettings.json --follow "$LIVE_BUILD"', follow_step)
        self.assertLess(
            pull_request_job.index("- name: Follow the live build"),
            pull_request_job.index("- name: Run addon builder"),
        )

        add_paths = pull_request_job.split("add-paths: |", 1)[1].split("sign-commits:", 1)[0]
        self.assertIn("appsettings.json", add_paths)

    def test_check_forever_live_build_follows_forever(self):
        check = job((REPOSITORY_ROOT / ".github/workflows/update.yml").read_text(encoding="utf-8"),
                    "check-forever-live-build")
        follow = step(check, "Compare the Forever live build against the declared interface")

        self.assertIn("continue-on-error: true", check.split("\n    steps:", 1)[0])
        self.assertIn("https://us.version.battle.net/v2/products/wowf/versions", follow)
        self.assertIn(
            'forever_game_version=$(python3 scripts/game_versions.py --settings appsettings.json'
            ' --follow-forever "${forever_build}")',
            follow,
        )
        self.assertIn(
            'python3 scripts/curseforge_game_versions.py --type forever --versions "${forever_game_version}"'
            " || forever_listed=$?",
            follow,
        )
        forever_wait = follow.split('if [ "${forever_listed}" -eq 3 ]; then', 1)[1].split("elif", 1)[0]
        self.assertEqual(forever_wait.strip().splitlines()[-1].strip(), 'forever_game_version=""')
        self.assertNotRegex(follow, r"(?m)^\s*game_version=")
        self.assertIn('elif [ "${forever_listed}" -ne 0 ]; then\n              exit "${forever_listed}"', follow)
        self.assertLess(follow.index("forever_listed=$?"),
                        follow.index('echo "forever_game_version=${forever_game_version}"'))
        self.assertIn('echo "forever_build=${forever_build}" >> "$GITHUB_OUTPUT"', follow)
        self.assertIn('if [ -n "${forever_game_version}" ]; then\n            echo', follow)

        self.assertIn("forever_build: ${{ steps.follow.outputs.forever_build }}", check)
        self.assertIn("forever_game_version: ${{ steps.follow.outputs.forever_game_version }}", check)
        self.assertIn("needs_update: ${{ steps.follow.outputs.needs_update }}", check)

    def test_retail_live_build_never_waits_on_forever(self):
        """A Forever outage must not hold back a retail patch-day bump."""
        retail = job((REPOSITORY_ROOT / ".github/workflows/update.yml").read_text(encoding="utf-8"),
                     "check-live-build")

        self.assertNotIn("products/wowf", retail)
        self.assertNotIn("--follow-forever", retail)
        self.assertNotIn("--type forever", retail)
        self.assertNotIn("forever_", retail)

    def test_create_pull_request_needs_and_gates_on_both_live_builds(self):
        pull_request_job = job((REPOSITORY_ROOT / ".github/workflows/update.yml").read_text(encoding="utf-8"),
                               "create-pull-request")
        header = pull_request_job.split("\n    steps:", 1)[0]
        needs = header.split("needs:", 1)[1].split("\n", 1)[0]

        self.assertIn(" check-live-build,", needs)
        self.assertIn(" check-forever-live-build ", needs)
        self.assertIn("needs.check-live-build.outputs.needs_update == 'true'", header)
        self.assertIn("needs.check-forever-live-build.outputs.needs_update == 'true'", header)

    def test_create_pull_request_follows_forever(self):
        updater = (REPOSITORY_ROOT / ".github/workflows/update.yml").read_text(encoding="utf-8")
        pull_request_job = job(updater, "create-pull-request")
        follow = step(pull_request_job, "Follow the Forever live build")

        self.assertIn("if: ${{ needs.check-forever-live-build.outputs.forever_game_version != '' }}", follow)
        self.assertIn("FOREVER_LIVE_BUILD: ${{ needs.check-forever-live-build.outputs.forever_build }}", follow)
        self.assertIn('--settings appsettings.json --follow-forever "$FOREVER_LIVE_BUILD"', follow)
        self.assertLess(pull_request_job.index("- name: Follow the Forever live build"),
                        pull_request_job.index("- name: Run addon builder"))

        describe = step(pull_request_job, "Describe the rendered addon changes")
        self.assertIn("FOREVER_VERSION: ${{ needs.check-forever-live-build.outputs.forever_game_version }}", describe)
        self.assertIn('--forever-version "$FOREVER_VERSION"', describe)
        self.assertIn(
            "- Forever game version: ${{ needs.check-forever-live-build.outputs.forever_game_version || 'unchanged' }}",
            pull_request_job,
        )

    def test_the_updater_never_pays_twice_for_the_same_audio(self):
        """Each run renders on a fresh checkout of main, so anything not merged is rendered again.

        An open update PR, a build that failed after rendering, or a run cancelled mid-build
        would each have the next scheduled run pay for the same files a second time.
        """
        updater = (
            REPOSITORY_ROOT / ".github/workflows/update.yml"
        ).read_text(encoding="utf-8")
        concurrency = updater.split("\nconcurrency:", 1)[1].split("\njobs:", 1)[0]
        self.assertIn("cancel-in-progress: false", concurrency)

        label = update_gate.FAILURE_LABEL
        gate = job(updater, "check-earlier-build")
        self.assertIn("continue-on-error: true", job(updater, "check-nsrt-vocabulary"))
        self.assertIn("continue-on-error: true", job(updater, "check-live-build"))
        self.assertIn("continue-on-error: true", job(updater, "check-forever-live-build"))
        self.assertNotIn("continue-on-error", gate)
        self.assertIn(
            "gh pr list --state open --limit 100 --json number,headRefName,isCrossRepository > pulls.json",
            gate,
        )
        self.assertIn(f"gh issue list --state open --label {label} --json number > issues.json", gate)
        self.assertIn("python3 scripts/update_gate.py --pulls pulls.json --issues issues.json", gate)
        self.assertIn('--event "$EVENT_NAME" --run-sha "$GITHUB_SHA" --main-sha "$main_sha"', gate)
        self.assertIn('--output "$GITHUB_OUTPUT"', gate)
        # A scheduled run has no event payload, so nothing may read the branch from github.event.
        self.assertIn('main_sha=$(gh api "repos/$GITHUB_REPOSITORY/commits/HEAD" --jq .sha)', gate)
        self.assertNotIn("github.event.repository", updater)
        self.assertIn("EVENT_NAME: ${{ github.event_name }}", gate)

        pull_request_job = updater.split("\n  create-pull-request:", 1)[1]
        header = pull_request_job.split("\n    steps:", 1)[0]
        self.assertIn("check-earlier-build", header.split("needs:", 1)[1].split("\n", 1)[0])
        self.assertIn("if: ${{ needs.check-earlier-build.outputs.blocked == 'false' && (", header)
        self.assertIn("timeout-minutes: 180", header)
        self.assertIn(f"branch: {update_gate.UPDATE_BRANCH_PREFIX}", pull_request_job)

        builder = step(pull_request_job, "Run addon builder")
        self.assertIn("id: builder", builder)
        # Only an interrupt the builder itself receives records its partial renders, and it has
        # to arrive with time left before the job's own limit.
        self.assertIn(
            "run: timeout -s INT -k 2m 155m dotnet run --project src/WoWVoxPack.Builder/WoWVoxPack.Builder.csproj",
            builder,
        )

        # Renders a failed build paid for come back before anything is planned or rendered, and
        # the free plan trips the builder's limits before the paid run spends on any pack.
        order = [
            "Restore the renders a failed build kept",
            "Plan the build",
            "Run addon builder",
            "Snapshot the rendered output",
            "Create a pull request",
        ]
        positions = [pull_request_job.index(f"- name: {name}\n") for name in order]
        self.assertEqual(positions, sorted(positions))
        restore = step(pull_request_job, "Restore the renders a failed build kept")
        self.assertIn('actions/artifacts?name=rendered-output&per_page=100', restore)
        self.assertIn(
            'select((.expired | not) and .workflow_run.head_branch == "main")] | sort_by(.created_at) | reverse',
            restore,
        )
        self.assertIn('gh run download "$run_id" --name rendered-output --dir "$RUNNER_TEMP/restore-$artifact_id"', restore)
        self.assertIn(
            'python3 scripts/rendered_output.py restore --from "$RUNNER_TEMP/restore-$artifact_id"', restore
        )
        self.assertNotIn("|| true", restore)
        self.assertIn(
            "run: dotnet run --project src/WoWVoxPack.Builder/WoWVoxPack.Builder.csproj -- --Matrix:DryRun true",
            step(pull_request_job, "Plan the build"),
        )
        snapshot = step(pull_request_job, "Snapshot the rendered output")
        self.assertIn(
            "if: always() && (steps.builder.outcome == 'success' || "
            "steps.builder.outcome == 'failure' || steps.builder.outcome == 'cancelled')",
            snapshot,
        )
        self.assertIn('python3 scripts/rendered_output.py collect --into "$RUNNER_TEMP/rendered-output"', snapshot)
        self.assertLess(snapshot.index("pkill -INT -f 'WoWVoxPack\\.Builder'"), snapshot.index("rendered_output.py collect"))
        keep = step(pull_request_job, "Keep the renders this failed build paid for")
        self.assertIn(
            "if: (failure() || cancelled()) && steps.snapshot.outcome == 'success' && "
            "steps.create-pull-request.outputs.pull-request-number == ''",
            keep,
        )
        self.assertIn("name: rendered-output", keep)
        self.assertIn("path: ${{ runner.temp }}/rendered-output", keep)
        # Once a PR holds the audio, no kept render may come back, even if auto-merge then
        # fails, and a failed delete must not stop the failure issue from closing.
        discard = step(pull_request_job, "Discard kept renders once a PR has them")
        self.assertIn("if: always() && steps.create-pull-request.outputs.pull-request-number != ''", discard)
        self.assertIn("continue-on-error: true", discard)
        self.assertIn('select((.expired | not) and .workflow_run.head_branch == "main") | .id', discard)
        self.assertIn('gh api -X DELETE "repos/$GITHUB_REPOSITORY/actions/artifacts/$artifact_id"', discard)

        close = pull_request_job.split("- name: Close the failed-build issue", 1)[1].split("\n      - ", 1)[0]
        self.assertIn("if: success()", close)
        self.assertIn(f"gh issue list --state open --label {label}", close)
        self.assertIn('gh issue close "$number"', close)

        report = pull_request_job.split("- name: File an issue when a build fails after rendering", 1)[1]
        self.assertIn(
            "if: (failure() || cancelled()) && (steps.builder.outcome == 'success' || "
            "steps.builder.outcome == 'failure' || steps.builder.outcome == 'cancelled') && "
            "steps.create-pull-request.outputs.pull-request-number == ''",
            report,
        )
        self.assertIn(f"gh label create {label} --force", report)
        self.assertIn(
            f"number=$(gh issue list --state open --label {label} --json number --jq '.[0].number')",
            report,
        )
        self.assertIn(f"--label {label}", report.split("gh issue create", 1)[1])
        self.assertIn('gh issue comment "$number"', report)

    def test_the_live_build_is_validated_before_the_log_prints_it(self):
        """The fetched table is untrusted; an unvalidated echo could inject workflow commands."""
        updater = (
            REPOSITORY_ROOT / ".github/workflows/update.yml"
        ).read_text(encoding="utf-8")
        check = job(updater, "check-live-build")

        self.assertIn("https://us.version.battle.net/v2/products/wow/versions", check)
        self.assertIn('build=$(python3 scripts/game_versions.py --live-build versions.txt)', check)
        self.assertLess(
            check.index("--live-build versions.txt"), check.index('echo "Live build: ${build}"')
        )
        self.assertIn("continue-on-error: true", check)

    def test_ffmpeg_comes_from_a_host_runners_can_reach(self):
        """setup-ffmpeg's johnvansickle.com source failed every CI run from runners."""
        installer = REPOSITORY_ROOT / "scripts/install_ffmpeg.sh"
        self.assertTrue(installer.stat().st_mode & 0o111, "install_ffmpeg.sh must be executable")

        for workflow in ("ci.yml", "update.yml"):
            contents = (REPOSITORY_ROOT / ".github/workflows" / workflow).read_text(
                encoding="utf-8"
            )
            self.assertNotIn("setup-ffmpeg", contents, workflow)
            self.assertIn("run: scripts/install_ffmpeg.sh", contents, workflow)

    def test_a_changed_composed_site_fails_the_update_run(self):
        """Hand-enumerated strings cannot regenerate, so drift must fail, not print.

        The composed sites are the one class the alert-vocabulary generation cannot cover:
        a new site's strings exist only at runtime. The verify step diffs the sites against
        the tracked snapshot, and a mismatch fails the job, which files the issue.
        """
        updater = (
            REPOSITORY_ROOT / ".github/workflows/update.yml"
        ).read_text(encoding="utf-8")
        self.assertIn("--composed nsrt-composed-sites.txt", updater)
        self.assertTrue((REPOSITORY_ROOT / "nsrt-composed-sites.txt").is_file())

    def test_release_creator_cannot_release_the_same_tag_twice(self):
        """The PAT that fixes the event also makes tag pushes re-enter this workflow.

        `create-release` still triggers on `push: tags: ['v*']`, and creating a release
        creates its tag. Without the guard the second run repackages, updates the release
        in place and uploads every archive to CurseForge again.
        """
        release_creator = (
            REPOSITORY_ROOT / ".github/workflows/create-release.yml"
        ).read_text(encoding="utf-8")

        self.assertIn("releases/tags/${RELEASE_TAG}", release_creator)
        # 200 skips, 404 releases, and anything else stops rather than guessing "not released".
        self.assertIn("Could not tell whether ${RELEASE_TAG} is already released", release_creator)
        self.assertIn(
            "released: ${{ steps.existing-release.outputs.skip != 'true' }}", release_creator
        )
        self.assertIn(
            "if: needs.create-release.outputs.released == 'true'", release_creator
        )
        for guarded in ("- name: Package artifacts", "- name: Create GitHub Release"):
            step = release_creator.index(guarded)
            # Only this step's own lines: a window that runs on reaches the next step's `if:`
            # and passes for a step that lost its guard.
            end = release_creator.find("\n      - name: ", step + len(guarded))
            if end == -1:
                end = len(release_creator)
            self.assertIn(
                "if: steps.existing-release.outputs.skip != 'true'",
                release_creator[step:end],
            )

    def test_every_upload_carries_the_notes_the_release_generated(self):
        """CurseForge shows whatever the upload sends, and it sent nothing until now.

        The action takes the changelog as an input; omitting it publishes a file with an
        empty changelog page, which is what every release through v12.1.0-r9 did.
        """
        release_creator = (
            REPOSITORY_ROOT / ".github/workflows/create-release.yml"
        ).read_text(encoding="utf-8")
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")

        self.assertIn("python scripts/release_notes.py", release_creator)
        github_release = step(job(release_creator, "create-release"), "Create GitHub Release")
        self.assertIn("body: ${{ steps.release-notes.outputs.changelog }}", github_release)
        self.assertIn("generate_release_notes: false", github_release)
        self.assertIn(
            "changelog: ${{ steps.release-notes.outputs.changelog }}", release_creator
        )
        self.assertIn(
            "changelog: ${{ needs.create-release.outputs.changelog }}", release_creator
        )
        # A multiline value only survives $GITHUB_OUTPUT behind a heredoc delimiter.
        self.assertIn('echo "changelog<<${delimiter}"', release_creator)
        self.assertIn("      changelog:\n        description:", publisher)
        self.assertIn("CHANGELOG: ${{ needs.plan-release.outputs.changelog }}", publisher)
        self.assertIn('--arg changelog "$CHANGELOG"', publisher)
        self.assertIn('changelog: $changelog, changelogType: "markdown"', publisher)
        self.assertIn('echo "changelog<<${delimiter}"', publisher)

    def test_updater_uses_the_rendered_summary_for_both_commit_and_pr(self):
        updater = (REPOSITORY_ROOT / ".github/workflows/update.yml").read_text()
        description = step(updater, "Describe the rendered addon changes")
        create_pr = step(updater, "Create a pull request")

        self.assertIn("python3 scripts/update_commit.py", description)
        self.assertIn("commit-message: ${{ steps.update-description.outputs.subject }}", create_pr)
        self.assertIn("title: ${{ steps.update-description.outputs.subject }}", create_pr)
        self.assertLess(updater.index("Describe the rendered addon changes"), updater.index("Create a pull request"))

    def test_generating_the_notes_cannot_release_a_tag_the_run_would_skip(self):
        """The notes step runs before packaging and must honour the same skip."""
        release_creator = (
            REPOSITORY_ROOT / ".github/workflows/create-release.yml"
        ).read_text(encoding="utf-8")

        step = release_creator.index("- name: Generate release notes")
        end = release_creator.find("\n      - name: ", step)
        self.assertIn(
            "if: steps.existing-release.outputs.skip != 'true'", release_creator[step:end]
        )

    def test_publisher_asks_for_no_permission_its_caller_lacks(self):
        """A called workflow can only be granted less than the job that calls it.

        The repository defaults its token to read, so a job in the publisher asking for
        anything more fails the whole release run rather than that one job.
        """
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")
        release_creator = (
            REPOSITORY_ROOT / ".github/workflows/create-release.yml"
        ).read_text(encoding="utf-8")

        self.assertNotIn("actions: write", publisher)
        self.assertNotIn("rerun-failed-jobs", publisher)
        call = release_creator.index("uses: ./.github/workflows/publish-to-curseforge.yml")
        self.assertIn("permissions:", release_creator[call - 300:call])
        self.assertIn("contents: read", release_creator[call - 300:call])

    def test_automatic_publish_requires_changed_package_contents(self):
        """Automatic releases gate one plan; manual recovery still forces the selection."""
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")

        called = publisher.split("workflow_call:", 1)[1].split("workflow_dispatch:", 1)[0]
        dispatched = publisher.split("workflow_dispatch:", 1)[1].split("concurrency:", 1)[0]
        self.assertRegex(called, r"force_publish:\n(?:        .*\n)*?        default: false")
        self.assertRegex(dispatched, r"force_publish:\n(?:        .*\n)*?        default: true")
        plan = publisher.index("  plan-release:")
        upload = publisher.index("  publish-addon:")
        self.assertIn("python scripts/plan_curseforge_release.py", publisher[plan:upload])
        self.assertIn("--force", publisher[plan:upload])
        self.assertNotIn("compare_addon_packages.py", publisher[upload:])
        self.assertIn("if: matrix.publish == true", publisher[upload:])

    def test_publisher_plans_once_before_expanding_the_upload_matrix(self):
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")
        plan = publisher[publisher.index("  plan-release:"):publisher.index("  publish-addon:")]
        upload = publisher[publisher.index("  publish-addon:"):]

        self.assertEqual(
            1, publisher.count('packages=$(python scripts/plan_curseforge_release.py')
        )
        self.assertIn("uses: actions/checkout@v7", plan)
        self.assertIn("packages:", plan)
        self.assertIn("needs: plan-release", upload)
        self.assertIn("matrix: ${{ fromJSON(needs.plan-release.outputs.matrix) }}", upload)
        self.assertNotIn("uses: actions/checkout@v7", upload)
        self.assertNotIn("voice-to-addon-to-project-id-json", publisher)
        self.assertIn("PROJECT_ID: ${{ matrix.project_id }}", upload)

    def test_uploads_resolve_game_versions_once_and_refuse_an_unknown_one(self):
        """An unknown version name used to be dropped, which uploads a file hidden from players."""
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")
        plan = publisher[publisher.index("  plan-release:"):publisher.index("  publish-addon:")]
        upload = publisher[publisher.index("  publish-addon:"):]

        self.assertNotIn("curseforge-upload", publisher)
        resolve = step(plan, "Resolve CurseForge game version IDs")
        self.assertIn('ids=$(python3 scripts/curseforge_game_versions.py --versions "$GAME_VERSIONS")', resolve)
        self.assertIn('echo "game_version_ids=${ids}" >> "$GITHUB_OUTPUT"', resolve)
        self.assertIn("game_version_ids: ${{ steps.game-version-ids.outputs.game_version_ids }}", plan)

        send = step(upload, "Upload to CurseForge")
        self.assertIn('--argjson versions "$game_version_ids"', send)
        self.assertIn("if [ \"$(jq '.gameVersions | length' metadata.json)\" -eq 0 ]; then", send)
        self.assertIn('-F "metadata=<metadata.json"', send)
        self.assertIn('-F "file=@current/${ARCHIVE}"', send)
        self.assertIn('"https://wow.curseforge.com/api/projects/${PROJECT_ID}/upload-file"', send)
        self.assertIn('if [ "$status" != "200" ]; then', send)
        self.assertNotIn("--retry", send)

    def test_upload_uses_flavor_game_versions(self):
        """A Forever file tagged with a retail version, or the reverse, reaches the wrong client."""
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")
        plan = publisher[publisher.index("  plan-release:"):publisher.index("  publish-addon:")]
        upload = publisher[publisher.index("  publish-addon:"):]

        self.assertIn("game_version_ids: ${{ steps.game-version-ids.outputs.game_version_ids }}", plan)
        self.assertIn(
            "forever_game_version_ids: ${{ steps.forever-game-version-ids.outputs.game_version_ids }}",
            plan,
        )
        forever_versions = step(plan, "Resolve Forever game versions")
        self.assertIn("if: steps.selection.outputs.forever == 'true'", forever_versions)
        self.assertIn(
            "python scripts/game_versions.py --settings release-appsettings.json --flavor forever",
            forever_versions,
        )
        forever_ids = step(plan, "Resolve CurseForge Forever game version IDs")
        self.assertIn("if: steps.forever-game-versions.outputs.game_versions != ''", forever_ids)
        self.assertIn(
            'ids=$(python3 scripts/curseforge_game_versions.py --type forever --versions "$GAME_VERSIONS")',
            forever_ids,
        )
        self.assertNotIn("--type", step(plan, "Resolve CurseForge game version IDs"))

        send = step(upload, "Upload to CurseForge")
        self.assertIn("FLAVOR: ${{ matrix.flavor }}", send)
        self.assertIn("RETAIL_GAME_VERSION_IDS: ${{ needs.plan-release.outputs.game_version_ids }}", send)
        self.assertIn(
            "FOREVER_GAME_VERSION_IDS: ${{ needs.plan-release.outputs.forever_game_version_ids }}", send
        )
        # An expression fallback (a && b || c) would hand an empty Forever list the retail IDs.
        self.assertNotIn("GAME_VERSION_IDS: ${{", send.replace("RETAIL_GAME_VERSION_IDS", "").replace(
            "FOREVER_GAME_VERSION_IDS", ""))
        self.assertIn('forever) game_version_ids="$FOREVER_GAME_VERSION_IDS" ;;', send)
        self.assertIn('retail) game_version_ids="$RETAIL_GAME_VERSION_IDS" ;;', send)
        self.assertIn('--argjson versions "$game_version_ids"', send)
        self.assertIn(
            "DISPLAY_NAME: ${{ matrix.addon }} (${{ matrix.voice }})"
            "${{ matrix.flavor == 'forever' && ' Forever' || '' }}"
            " ${{ needs.plan-release.outputs.release_tag }}",
            send,
        )

    def test_forever_flavor_reaches_every_matrix_entry(self):
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")
        plan_step = step(job(publisher, "plan-release"), "Download assets and plan uploads")

        self.assertIn('"flavor":"unchanged"', plan_step)
        self.assertIn('{include: [$packages[] + {publish: true}]}', plan_step)

    def test_a_tag_without_forever_settings_publishes_retail_only(self):
        """Older tags have no Forever section, archives or game version to upload under."""
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")
        plan = job(publisher, "plan-release")
        forever_versions = step(plan, "Resolve Forever game versions")
        plan_step = step(plan, "Download assets and plan uploads")

        self.assertIn("jq -e '.Forever.Interface' release-appsettings.json", forever_versions)
        self.assertIn(
            "FOREVER_GAME_VERSIONS: ${{ steps.forever-game-versions.outputs.game_versions }}",
            plan_step,
        )
        self.assertIn('if [ -z "$FOREVER_GAME_VERSIONS" ]; then', plan_step)
        self.assertIn("selection_args+=(--no-forever)", plan_step)
        self.assertLess(
            plan_step.index("selection_args+=(--flavors"), plan_step.index("--list-assets")
        )

    def test_a_manual_publish_can_choose_the_game_flavor(self):
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")
        for trigger in ("workflow_call", "workflow_dispatch"):
            inputs = publisher.split(f"\n  {trigger}:\n", 1)[1].split("\n  workflow_dispatch:", 1)[0]
            if trigger == "workflow_dispatch":
                inputs = publisher.split("\n  workflow_dispatch:\n", 1)[1].split("\nconcurrency:", 1)[0]
            self.assertIn("\n      flavors:\n", inputs, trigger)
        plan = job(publisher, "plan-release")
        for name in ("Resolve selection", "Download assets and plan uploads"):
            selection = step(plan, name)
            self.assertIn("FLAVORS_INPUT: ${{ inputs.flavors }}", selection, name)
            self.assertIn('selection_args+=(--flavors "[$FLAVORS_INPUT]")', selection, name)

        retail_only = subprocess.run(
            [sys.executable, "scripts/plan_curseforge_release.py", "--current-tag", "v1",
             "--list-flavors", "--flavors", '["retail"]'],
            cwd=REPOSITORY_ROOT, capture_output=True, text=True, check=True,
        ).stdout.split()
        self.assertEqual(retail_only, ["retail"])
        self.assertIn(
            'if grep -Fxq forever <<< "$flavors"; then',
            step(plan, "Resolve selection"),
        )
        self.assertIn(
            "if: steps.selection.outputs.forever == 'true'",
            step(plan, "Resolve Forever game versions"),
        )
        self.assertIn(
            "if: steps.forever-game-versions.outputs.game_versions != ''",
            step(plan, "Resolve CurseForge Forever game version IDs"),
        )

    def test_non_build_checkouts_exclude_generated_output(self):
        """Jobs that never read output must not materialize half a gigabyte of audio."""
        for workflow in ("ci.yml", "publish-to-curseforge.yml", "update.yml"):
            contents = (REPOSITORY_ROOT / ".github/workflows" / workflow).read_text(
                encoding="utf-8"
            )
            steps = checkout_steps(contents)
            self.assertTrue(steps, workflow)
            for checkout in steps:
                if "fetch-depth: 0" in checkout:
                    continue
                self.assertIn("filter: blob:none", checkout, workflow)
                self.assertIn("sparse-checkout: |", checkout, workflow)
                self.assertIn("          /*", checkout, workflow)
                self.assertIn("          !/output/", checkout, workflow)
                self.assertIn("          !/output-forever/", checkout, workflow)
                self.assertIn("sparse-checkout-cone-mode: false", checkout, workflow)

    def test_release_runs_when_forever_output_changes(self):
        release = (REPOSITORY_ROOT / ".github/workflows/create-release.yml").read_text(
            encoding="utf-8"
        )

        self.assertIn("      - 'output-forever/**'", release)

    def test_update_checkout_avoids_historical_audio(self):
        """The updater needs current output, but never the audio from older commits."""
        updater = (REPOSITORY_ROOT / ".github/workflows/update.yml").read_text(
            encoding="utf-8"
        )
        checkout = next(
            step for step in checkout_steps(updater) if "fetch-depth: 0" in step
        )

        self.assertIn("filter: blob:none", checkout)
        self.assertIn("fetch-depth: 0", checkout)
        self.assertNotIn("!/output/", checkout)

    def test_curseforge_project_ids_come_from_the_planned_matrix(self):
        publisher = (
            REPOSITORY_ROOT / ".github/workflows/publish-to-curseforge.yml"
        ).read_text(encoding="utf-8")
        upload = publisher[publisher.index("  publish-addon:"):]

        self.assertIn("PROJECT_ID: ${{ matrix.project_id }}", upload)
        self.assertIn("RELATIONS: ${{ matrix.relations }}", upload)
        self.assertNotRegex(publisher, r"\b1648(?:855|938|940)\b")
        self.assertNotIn("voice-to-addon-to-project-id-json", publisher)


class HardeningTests(unittest.TestCase):
    WORKFLOWS = REPOSITORY_ROOT / ".github/workflows"

    def read(self, name):
        return (self.WORKFLOWS / name).read_text(encoding="utf-8")

    def test_no_job_is_granted_everything(self):
        for workflow in sorted(self.WORKFLOWS.glob("*.yml")):
            self.assertNotIn("write-all", workflow.read_text(encoding="utf-8"), workflow.name)

    def test_the_pat_reaches_only_the_steps_that_need_it(self):
        """A job-wide PAT reaches the builder, ffmpeg and every upstream parser."""
        for workflow in sorted(self.WORKFLOWS.glob("*.yml")):
            for line in workflow.read_text(encoding="utf-8").splitlines():
                if "secrets.WORKFLOW_RELEASE_PAT" in line:
                    indent = len(line) - len(line.lstrip())
                    self.assertGreaterEqual(indent, 10, f"{workflow.name}: {line.strip()}")

    def test_the_update_build_job_gets_only_what_it_uses(self):
        build = job(self.read("update.yml"), "create-pull-request")
        header = build.split("\n    steps:", 1)[0]

        self.assertIn("    permissions:\n      contents: read\n      actions: write\n      issues: write\n", header)
        self.assertNotIn("GH_TOKEN", header)

    def test_a_live_build_waits_for_curseforge_to_list_its_version(self):
        follow = step(job(self.read("update.yml"), "check-live-build"),
                      "Compare the live build against the declared interfaces")

        self.assertIn("CURSEFORGE_API_TOKEN: ${{ secrets.CURSEFORGE_API_TOKEN }}", follow)
        self.assertIn('python3 scripts/curseforge_game_versions.py --versions "${game_version}" || listed=$?', follow)
        self.assertIn('if [ "${listed}" -eq 3 ]; then', follow)
        self.assertIn('elif [ "${listed}" -ne 0 ]; then\n              exit "${listed}"', follow)
        self.assertLess(follow.index("listed=$?"), follow.index('echo "game_version=${game_version}"'))

    CHECKS = {
        "check-nsrt-vocabulary": ("NSRT", "The NSRT vocabulary check is failing"),
        "check-bigwigs-spells": ("SPELLS", "The BigWigs spell check is failing"),
        "check-live-build": ("LIVE", "The live build check is failing"),
        "check-forever-live-build": ("FOREVER", "The Forever live build check is failing"),
    }

    def test_only_the_reporter_can_write_issues(self):
        """The checks parse untrusted upstream content, so none of them may write issues."""
        updater = self.read("update.yml")
        reporter = job(updater, "report-check-failures")
        header = reporter.split("\n    steps:", 1)[0]

        self.assertIn("    needs: [ check-nsrt-vocabulary, check-bigwigs-spells, check-live-build,"
                      " check-forever-live-build ]\n", header)
        self.assertIn("    if: ${{ !cancelled() }}\n", header)
        self.assertIn("    permissions:\n      issues: write\n    steps:", reporter)
        self.assertNotIn("actions/checkout", reporter)
        self.assertNotIn("continue-on-error:", reporter)
        for name in self.CHECKS:
            check = job(updater, name)
            self.assertIn("    permissions:\n      contents: read\n    outputs:", check, name)
            self.assertNotIn("gh issue", check, name)

    def test_each_check_reports_ok_only_from_its_last_step(self):
        """A check that stops early must leave ok unset; its result is no signal under continue-on-error."""
        updater = self.read("update.yml")
        for name, (prefix, _) in self.CHECKS.items():
            check = job(updater, name)
            self.assertIn("continue-on-error: true", check.split("\n    steps:", 1)[0], name)
            self.assertIn("      ok: ${{ steps.passed.outputs.ok }}\n", check, name)
            last = re.split(r"(?m)^      - ", check)[-1]
            self.assertTrue(last.startswith("name: Mark this check as passed\n"), name)
            self.assertIn("id: passed", last, name)
            self.assertIn('run: echo "ok=true" >> "$GITHUB_OUTPUT"', last, name)
            self.assertNotIn("if:", last, name)
            env = step(job(updater, "report-check-failures"), "File, update or close each check's failure issue")
            self.assertIn(f"{prefix}_OK: ${{{{ needs.{name}.outputs.ok }}}}", env, name)
            self.assertIn(f"{prefix}_RESULT: ${{{{ needs.{name}.result }}}}", env, name)

    def test_no_check_failure_holds_back_the_build(self):
        """The reporter waits on the checks; the build must never wait on the reporter."""
        updater = self.read("update.yml")
        header = job(updater, "create-pull-request").split("\n    steps:", 1)[0]

        self.assertNotIn("report-check-failures", header)
        self.assertNotIn("needs.check-nsrt-vocabulary.result", header)
        self.assertNotIn("needs.check-nsrt-vocabulary.outputs.ok", header)
        for name in self.CHECKS:
            self.assertIn(f" {name}", header.split("needs:", 1)[1].split("\n", 1)[0], name)

    # Logs every call, lists the open issues in OPEN (JSON, title to numbers) for TITLE, and
    # fails any call that mentions FAIL_TITLE or starts with FAIL_CALL.
    FAKE_GH = textwrap.dedent("""\
        echo "$*" >> "$LOG"
        if { [ -n "$FAIL_TITLE" ] && [[ "$*" == *"$FAIL_TITLE"* ]]; } \\
            || { [ -n "$FAIL_CALL" ] && [[ "$*" == "$FAIL_CALL"* ]]; }; then
          echo 'gh: Server Error (HTTP 500)' >&2
          exit 1
        fi
        if [ "$1 $2" = "issue list" ]; then
          python3 -c 'import json, os; [print(n) for n in json.loads(os.environ["OPEN"]).get(os.environ["TITLE"], [])]'
        fi
        """)

    def report(self, open_issues, fail_title="", fail_call="", **checks):
        """Run the reporter; checks maps a prefix to (result, ok). Returns its exit code and gh calls."""
        script = run_block(step(job(self.read("update.yml"), "report-check-failures"),
                                "File, update or close each check's failure issue"))
        environment = {"OPEN": json.dumps(open_issues), "FAIL_TITLE": fail_title, "FAIL_CALL": fail_call,
                       "RUN_URL": "https://example.invalid/runs/1"}
        for prefix in ("NSRT", "SPELLS", "LIVE", "FOREVER"):
            result, ok = checks.get(prefix, ("success", "true"))
            environment[f"{prefix}_RESULT"], environment[f"{prefix}_OK"] = result, ok
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            log = directory / "gh.log"
            log.touch()
            completed = run_script(script, directory, self.FAKE_GH, LOG=str(log), **environment)
            calls = [line for line in log.read_text().splitlines() if not line.startswith("issue list")]
            return completed.returncode, calls

    def test_a_failing_check_files_its_issue_once(self):
        live = "The live build check is failing"
        for label, outcome in (("failed before its last step", ("success", "")),
                               ("timed out", ("cancelled", "")),
                               ("failed", ("failure", ""))):
            with self.subTest(label):
                code, calls = self.report({}, LIVE=outcome)
                self.assertEqual(0, code)
                self.assertEqual([f"issue create --title {live} --body https://example.invalid/runs/1"], calls)

    def test_a_check_still_failing_comments_on_the_open_issue(self):
        nsrt = "The NSRT vocabulary check is failing"
        code, calls = self.report({nsrt: [12, 15]}, NSRT=("success", ""))

        self.assertEqual(0, code)
        self.assertEqual(["issue comment 12 --body Still failing: https://example.invalid/runs/1"], calls)

    def test_a_recovered_check_closes_every_open_issue(self):
        forever = "The Forever live build check is failing"
        code, calls = self.report({forever: [3, 4]})

        self.assertEqual(0, code)
        self.assertEqual(["issue close 3 --comment Passing again: https://example.invalid/runs/1",
                          "issue close 4 --comment Passing again: https://example.invalid/runs/1"], calls)

    def test_one_issue_failing_to_close_still_closes_the_rest(self):
        forever = "The Forever live build check is failing"
        code, calls = self.report({forever: [3, 4]}, fail_call="issue close 3 ")

        self.assertNotEqual(0, code)
        self.assertEqual(["issue close 3 --comment Passing again: https://example.invalid/runs/1",
                          "issue close 4 --comment Passing again: https://example.invalid/runs/1"], calls)

    def test_a_skipped_check_neither_files_nor_closes(self):
        live = "The live build check is failing"
        code, calls = self.report({live: [8]}, LIVE=("skipped", ""))

        self.assertEqual(0, code)
        self.assertEqual([], calls)

    def test_one_title_failing_to_report_still_reports_the_others(self):
        nsrt, live = "The NSRT vocabulary check is failing", "The live build check is failing"
        code, calls = self.report({live: [5]}, fail_title=nsrt, NSRT=("success", ""),
                                  LIVE=("success", ""), FOREVER=("success", ""))

        self.assertNotEqual(0, code)
        self.assertEqual([
            "issue comment 5 --body Still failing: https://example.invalid/runs/1",
            "issue create --title The Forever live build check is failing --body https://example.invalid/runs/1",
        ], calls)

    def test_a_failed_issue_lookup_never_files_a_duplicate(self):
        nsrt = "The NSRT vocabulary check is failing"
        code, calls = self.report({nsrt: [12]}, fail_title=nsrt, NSRT=("success", ""))

        self.assertNotEqual(0, code)
        self.assertEqual([], calls)

    def test_the_pr_lists_the_callouts_the_build_rendered(self):
        """Title and body come from one diff of the rendered Core.lua, never the vocabulary.

        The script writes the lists to GITHUB_OUTPUT itself, behind a delimiter an upstream
        file name cannot guess.
        """
        updater = self.read("update.yml")
        build = job(updater, "create-pull-request")
        describe = step(build, "Describe the rendered addon changes")
        create_pr = step(build, "Create a pull request")

        self.assertIn("id: update-description", describe)
        self.assertIn('--forever-version "$FOREVER_VERSION" --output "$GITHUB_OUTPUT"', describe)
        self.assertIn("New callouts:\n            ```\n            ${{ steps.update-description.outputs.added }}\n",
                      create_pr)
        self.assertIn("Removed callouts:\n            ```\n            ${{ steps.update-description.outputs.removed }}\n",
                      create_pr)

        vocabulary = job(updater, "check-nsrt-vocabulary")
        self.assertNotRegex(vocabulary.split("\n    steps:", 1)[0], r"\b(added|removed):")
        compare = step(vocabulary, "Compare against the tracked vocabulary")
        self.assertNotRegex(compare, r"\bcomm\b|<<")
        self.assertIn('echo "needs_update=${needs_update}" >> "$GITHUB_OUTPUT"', compare)
        self.assertNotIn("outputs.added", updater.replace("steps.update-description.outputs.added", ""))
        self.assertNotIn("outputs.removed", updater.replace("steps.update-description.outputs.removed", ""))
        self.assertNotIn("version_changed", updater)

    def test_the_vocabulary_comparison_decides_per_file(self):
        """A string upstream records moves files; a union would see no change and skip the build.

        The log shows which names moved, and nothing upstream named can reach GITHUB_OUTPUT
        or start a line as a workflow command.
        """
        compare = run_block(step(job(self.read("update.yml"), "check-nsrt-vocabulary"),
                                 "Compare against the tracked vocabulary"))
        cases = {
            "unchanged": (("Soak\nRune\nRunOut\n", "Waves\n"), ("RunOut\nRune\nSoak\n", "Waves\n"),
                          "false", []),
            "comments only": (("# tracked\nSoak\n", "# tracked\n"),
                              ("# regenerated\n# by update.yml\nSoak\n", "# regenerated\n"), "false", []),
            "moved": (("Soak\n", "Waves\n"), ("Soak\nWaves\n", ""), "true", ["> Waves", "< Waves"]),
            "added": (("Soak\n", ""), ("Soak\nBait Pool\n", ""), "true", ["> Bait Pool"]),
            "removed": (("Soak\n", "Waves\n"), ("Soak\n", ""), "true", ["< Waves"]),
            "command-like": (("Soak\n", ""), ("Soak\n::error::spoofed\n", ""), "true", ["> ::error::spoofed"]),
        }
        for label, (old, new, expected, logged) in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                for name, tracked, generated in zip(("nsrt-vocabulary", "nsrt-alert-vocabulary"), old, new):
                    (directory / f"{name}.txt").write_text("# header\n" + tracked, encoding="utf-8")
                    (directory / f"{name}.new").write_text("# header\n" + generated, encoding="utf-8")
                output = directory / "output.txt"
                result = run_script(compare, directory, "exit 1\n", GITHUB_OUTPUT=str(output))
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(f"needs_update={expected}\n", output.read_text())
                lines = result.stdout.splitlines()
                self.assertEqual(sorted(logged), sorted(line for line in lines if line.startswith(("<", ">"))))
                self.assertFalse([line for line in lines if line.startswith("::")])

    def test_a_partial_spell_list_builds_and_still_fails_the_check(self):
        check = job(self.read("update.yml"), "check-bigwigs-spells")
        script = run_block(step(check, "List the announced spells without a recording"))
        for code, expected, output_text in ((0, 0, ""), (3, 0, "incomplete=true\n"), (1, 1, "")):
            with self.subTest(code), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                (directory / "bin").mkdir()
                for name, body in (("curl", "exit 0"), ("python3", f'[[ "$*" == *generate* ]] && exit {code}\necho 1.2.3.4')):
                    (directory / "bin" / name).write_text(f"#!/bin/bash\n{body}\n")
                    (directory / "bin" / name).chmod(0o755)
                output = directory / "output.txt"
                output.touch()
                result = run_script(script, directory, "exit 1\n", GITHUB_OUTPUT=str(output))
                self.assertEqual(expected, result.returncode, result.stderr)
                self.assertEqual(output_text, output.read_text())

        failure = step(check, "Fail when the list leaves something out")
        self.assertIn("if: steps.list-spells.outputs.incomplete == 'true'", failure)
        self.assertIn("exit 1", failure)
        self.assertLess(check.index("- name: Upload the new spells"), check.index("- name: Fail when the list"))

    def test_the_spell_comparison_ignores_comments_and_order(self):
        compare = run_block(step(job(self.read("update.yml"), "check-bigwigs-spells"),
                                 "Compare against the tracked spells"))
        cases = {
            "unchanged": ("; by hand\n1\tA\n2\tB\n", "; generated\n\n2\tB\n1\tA\n", "false", []),
            "added": ("1\tA\n", "1\tA\n2\tB\n", "true", ["> 2\tB"]),
            "caught up": ("1\tA\n", "; none\n", "true", ["< 1\tA"]),
            "still empty": ("; none\n", "; none\n\n", "false", []),
        }
        for label, (tracked, generated, expected, logged) in cases.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as temporary:
                directory = Path(temporary)
                (directory / "bigwigs-voice-pending-spells.txt").write_text(tracked)
                (directory / "bigwigs-voice-pending-spells.new").write_text(generated)
                output = directory / "output.txt"
                result = run_script(compare, directory, "exit 1\n", GITHUB_OUTPUT=str(output))
                self.assertEqual(0, result.returncode, result.stderr)
                self.assertEqual(f"needs_update={expected}\n", output.read_text())
                self.assertEqual(logged, [line for line in result.stdout.splitlines()
                                          if line.startswith(("<", ">"))])

    def test_a_release_packages_and_tags_its_own_merge(self):
        release_creator = self.read("create-release.yml")
        commit = "${{ github.event.pull_request.merge_commit_sha || github.sha }}"

        self.assertIn("concurrency:\n  group: create-release\n", release_creator)
        self.assertIn(f"ref: {commit}", release_creator)
        self.assertIn(f"target_commitish: {commit}", release_creator)
        self.assertIn("    permissions:\n      contents: read\n", job(release_creator, "create-release"))

    def test_the_gcp_key_file_is_never_committed(self):
        self.assertIn("\ngha-creds-*.json\n", (REPOSITORY_ROOT / ".gitignore").read_text(encoding="utf-8"))


class UpdateFetchTests(unittest.TestCase):
    # Logs each call. FILE answers successive contents reads (comma-separated, the last
    # repeating) and REPO the repository check: ok, 404, 500, bare404 (gh's non-JSON form)
    # or notfound (the message with no status).
    FAKE_GH = textwrap.dedent("""\
        echo "gh $*" >> calls.log
        case "$*" in
          *contents/bigwigs-voice-version.txt*)
            IFS=, read -ra modes <<< "$FILE"
            n=$(grep -c contents/ calls.log)
            mode=${modes[n - 1]:-${modes[-1]}} ;;
          *) mode=$REPO ;;
        esac
        case "$mode" in
          ok) [[ "$*" == *--silent* ]] || printf 'v12.1.0.4\\n' ;;
          404) echo '{"message":"Not Found","status":"404"}'; echo 'gh: Not Found (HTTP 404)' >&2; exit 1 ;;
          bare404) echo 'HTTP 404: Not Found (https://api.github.com/repos/owner/repo)' >&2; exit 1 ;;
          notfound) echo 'gh: Not Found' >&2; exit 1 ;;
          *) echo '{"message":"Server Error"}'; echo 'gh: Server Error (HTTP 500)' >&2; exit 1 ;;
        esac
        """)

    def setUp(self):
        self.updater = (REPOSITORY_ROOT / ".github/workflows/update.yml").read_text(encoding="utf-8")
        self.check = job(self.updater, "check-bigwigs-voice-version")

    def previous_version(self, file_mode, repo_mode="ok"):
        """Run the fetch, then the compare step if it passed.

        Returns the fetch result, needs_update, the fetched version, and the logged calls.
        """
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "version.txt").write_text("v12.1.0.4\n", encoding="utf-8")
            (directory / "calls.log").touch()
            (directory / "bin").mkdir()
            (directory / "bin/sleep").write_text('#!/bin/bash\necho "sleep $*" >> calls.log\n')
            (directory / "bin/sleep").chmod(0o755)
            output = directory / "output.txt"
            output.touch()
            environment = {"FILE": file_mode, "REPO": repo_mode, "GITHUB_REPOSITORY": "owner/repo",
                           "GITHUB_OUTPUT": str(output), "FORCE": "false"}
            fetch = run_script(run_block(step(self.check, "Get previous version")), directory,
                               self.FAKE_GH, **environment)
            calls = (directory / "calls.log").read_text().splitlines()
            previous = directory / "previous-version.txt"
            version = previous.read_text() if previous.exists() else None
            if fetch.returncode != 0:
                return fetch, None, version, calls
            compare = run_script(run_block(step(self.check, "Compare versions")), directory,
                                 self.FAKE_GH, **environment)
            self.assertEqual(0, compare.returncode, compare.stderr)
            needs_update = re.search(r"(?m)^needs_update=(\w+)$", output.read_text()).group(1)
            return fetch, needs_update, version, calls

    @staticmethod
    def reads(calls):
        return sum("contents/bigwigs-voice-version.txt" in call for call in calls)

    def test_an_unchanged_version_starts_no_build(self):
        fetch, needs_update, version, calls = self.previous_version("ok")

        self.assertEqual(0, fetch.returncode, fetch.stderr)
        self.assertEqual("false", needs_update)
        self.assertEqual(1, self.reads(calls))

    def test_a_missing_version_file_builds_as_a_first_run(self):
        """A 404 is an answer, not a blip: it is never retried and never slept on."""
        fetch, needs_update, version, calls = self.previous_version("404")

        self.assertEqual(0, fetch.returncode, fetch.stderr)
        self.assertEqual("true", needs_update)
        self.assertIsNone(version)
        self.assertEqual(1, self.reads(calls))
        self.assertFalse([call for call in calls if call.startswith("sleep")])

    def test_a_transient_error_is_retried(self):
        fetch, needs_update, version, calls = self.previous_version("500,ok")

        self.assertEqual(0, fetch.returncode, fetch.stderr)
        self.assertEqual("v12.1.0.4\n", version)
        self.assertEqual("false", needs_update)
        self.assertEqual(2, self.reads(calls))
        self.assertIn("sleep 10", calls)

    def test_an_error_that_outlasts_the_retries_fails(self):
        fetch, needs_update, version, calls = self.previous_version("500")

        self.assertNotEqual(0, fetch.returncode)
        self.assertIsNone(needs_update)
        self.assertEqual(3, self.reads(calls))
        self.assertEqual(["sleep 10", "sleep 10"], [call for call in calls if call.startswith("sleep")])

    def test_a_failed_lookup_fails_rather_than_starting_a_build(self):
        """The compare step reads a missing file as a first run, which pays for a full build.

        Only gh's own "(HTTP 404)" form means the file is missing; a message that merely
        mentions 404 or Not Found is some other failure.
        """
        for file_mode, repo_mode in (("500", "ok"), ("404", "404"), ("404", "500"),
                                     ("bare404", "ok"), ("notfound", "ok")):
            with self.subTest(file=file_mode, repo=repo_mode):
                fetch, needs_update, version, calls = self.previous_version(file_mode, repo_mode)
                self.assertNotEqual(0, fetch.returncode)
                self.assertIsNone(needs_update)
                self.assertIsNone(version)

    def test_the_token_reaches_gh_through_the_environment(self):
        previous = step(self.check, "Get previous version")

        self.assertIn("GH_TOKEN: ${{ secrets.GITHUB_TOKEN }}", previous.split("run: |", 1)[0])
        self.assertNotIn("${{", run_block(previous))
        self.assertNotIn("|| true", previous)

    def test_nsrt_downloads_its_default_branch_without_an_api_lookup(self):
        download = step(job(self.updater, "check-nsrt-vocabulary"), "Download the NSRT default branch")

        self.assertIn("curl -sfL https://github.com/Reloe/NorthernSkyRaidTools/archive/HEAD.tar.gz", download)
        self.assertIn("| tar -xz -C nsrt-src --strip-components=1", download)
        commands = re.sub(r"(?m)^\s*#.*\n", "", run_block(download))
        self.assertNotIn("gh api", commands)
        self.assertNotRegex(commands, r"releases|refs/tags|/tarball/|\$\{\{")

    def test_no_debug_listing_is_left_in_the_updater(self):
        self.assertNotRegex(self.updater, r"(?m)^\s*ls\b")


if __name__ == "__main__":
    unittest.main()
