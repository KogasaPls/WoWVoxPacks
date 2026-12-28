import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location(
    "generate_bigwigs_pending_spells", REPOSITORY_ROOT / "scripts/generate_bigwigs_pending_spells.py")
generator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(generator)

LOADER = """\
	public.isNext = build >= 120200
			currentSeason = {
				[2811] = lw_cs, -- Beta Only
			},
			currentSeason = {
				[1762] = not public.isNext and lw_cs or nil, -- Kings' Rest
				[1195] = public.isNext and lw_cs or nil, -- Iron Docks
			},
"""
TOC = "## Title: BigWigs [|cffeda55fThe Venomous Abyss|r]\n## X-BigWigs-LoadOn-InstanceId: 3004\n\nUlatek.lua\n!Options.lua\n"
MODULE = '''
local mod, CL = BigWigs:NewBoss("Ula'tek", 3004, 2895)
mod:SetAuraData({
	{1302842, note = "x"}, -- Toxic Burn
})
function mod:GetOptions()
	return {
		"stages",
		1310738, -- Toxic Womb
		{1310763, "EMPHASIZE"}, -- Fester Burst
		1292188, -- Caustic Waves
		-- 1111111, -- Dropped
		1299757, -- Toxic Incubation
	}, {
		[1310738] = CL.mythic,
	}
end
function mod:Womb()
	self:PlaySound("stages", "long")
	self:PlaySound(1292188, "alert")
	self:PlaySound(1310763, "info")
	self:PlaySound(1310738, "info")
	--self:PlaySound(1299757, "warning") -- Aura sound
	--[[
	self:PlaySound(1299757, "warning")
	]]
end
'''

# A dungeon from an old expansion: the live client only runs the second options and handlers.
DUNGEON = '''
local mod, CL = BigWigs:NewBoss("Dazar", 1762, 2172)
function mod:GetOptions()
	return {
		268586, -- Blade Combo
		269231, -- Hunting Leap
	}
end
function mod:OnBossEnable()
	self:Log("SPELL_CAST_START", "BladeCombo", 268586)
	self:Log("SPELL_CAST_START", "HuntingLeap", 269231)
end
if mod:Retail() then -- Midnight+
	function mod:GetOptions()
		return {
			268586, -- Blade Combo
			1303488, -- Savage Maul
			1303115, -- Aerial Smash
		}
	end
	function mod:OnBossEnable()
		self:Log("SPELL_CAST_START", "SavageMaul", 1303488)
	end
end
function mod:BladeCombo(args)
	self:Say(args.spellId, nil, nil, "BladeCombo")
	self:PlaySound(args.spellId, "alert")
end
function mod:HuntingLeap(args)
	self:PlaySound(269231, "alert")
	self:PlaySound(args.spellId, "alert")
end
function mod:SavageMaul(args)
	self:PlaySound(args.spellId, "alarm")
end
'''
IRON_DOCKS = 'BigWigs:NewBoss("Skulloc", 1195, 1238)\n'
LITTLEWIGS_TOC = """\
## Title: LittleWigs
BfA\\KingsRest\\Dazar.lua [AllowLoadGameType standard]
WoD\\IronDocks\\Skulloc.lua [AllowLoadGameType standard]
Classic\\Old.lua [AllowLoadGameType vanilla]
"""


class GenerateBigWigsPendingSpellsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.game = {1292188: "Caustic Waves", 1303488: "Savage Maul"}
        self.write("voice/Tools/spells-mid-raid.txt", "; Boss: Ula'tek\n1292188\tCaustic Waves\n")
        self.write("bigwigs/Loader.lua", LOADER)
        self.write("bigwigs/Abyss/BigWigs_Abyss.toc", TOC)
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE)
        self.write("bigwigs/Abyss/!Options.lua", "")
        self.write("littlewigs/LittleWigs.toc", LITTLEWIGS_TOC)
        self.write("littlewigs/BfA/KingsRest/Dazar.lua", 'BigWigs:NewBoss("Dazar", 1762, 2172)\n')
        self.write("littlewigs/WoD/IronDocks/Skulloc.lua", IRON_DOCKS)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def generate(self, build="12.1.7.71586", tracked="", game=None):
        return generator.generate(self.root / "bigwigs", self.root / "littlewigs", self.root / "voice",
                                  build, tracked, self.game if game is None else game)

    @staticmethod
    def spells(text):
        return [line for line in text.splitlines() if line and not line.startswith(";")]

    def entries(self, build="12.1.7.71586"):
        text, refused = self.generate(build)
        self.assertEqual([], refused)
        return self.spells(text)

    def test_lists_announced_spells_the_voice_pack_lacks_in_option_order(self):
        self.assertEqual(["1310738\tToxic Womb", "1310763\tFester Burst"], self.entries())
        self.assertIn("; Zone: The Venomous Abyss\n", self.generate()[0])
        self.assertIn("; Boss: Ula'tek\n", self.generate()[0])

    def test_a_renamed_spell_is_listed_until_the_voice_pack_has_the_new_name(self):
        def renamed(voiced, *entries):
            self.write("voice/Tools/spells-mid-raid.txt", f"1292188\t{voiced}\n")
            self.assertEqual([*entries, "1310738\tToxic Womb", "1310763\tFester Burst"], sorted(self.entries()))

        renamed("Toxic Tide", "1292188\tCaustic Waves")
        renamed("Caustic Waves")
        renamed("Caustic=kɔːstɪk waves")
        self.game[1292188] = "Judgment"
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("Caustic Waves", "Judgement"))
        renamed("Judgment")
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("Caustic Waves", "XXX check this"))
        renamed("Caustic Waves")

    def test_a_tracked_rename_outlives_its_comment(self):
        """Dropping it would record the old name again, and the new one again after that."""
        self.write("voice/Tools/spells-mid-raid.txt", "1292188\tToxic Tide\n")
        tracked = "1292188\tCaustic Waves\n"
        for comment in ("-- Costic Waves", "", "-- Caustic Waves XXX check"):
            for module in (MODULE, MODULE.replace('PlaySound(1310738,', "PlaySound(key,")):
                with self.subTest(comment):
                    self.write("bigwigs/Abyss/Ulatek.lua", module.replace("-- Caustic Waves", comment))
                    self.assertIn(tracked.strip(), self.spells(self.generate(tracked=tracked)[0]))
        self.game[1292188] = "Toxic Tide"
        self.assertNotIn(tracked.strip(), self.spells(self.generate(tracked=tracked)[0]))

    def test_a_typo_in_a_comment_does_not_replace_a_recording(self):
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("Caustic Waves", "Costic Waves"))
        self.assertEqual(2, len(self.entries()))

    def test_without_the_games_names_only_tracked_renames_stand(self):
        self.write("voice/Tools/spells-mid-raid.txt", "1292188\tToxic Tide\n")
        for tracked, listed in (("", 2), ("1292188\tCaustic Waves\n", 3)):
            with self.subTest(tracked=tracked):
                text, refused = self.generate(tracked=tracked, game={})
                self.assertEqual(listed, len(self.spells(text)))
                self.assertEqual(1, len(refused), refused)

    def test_the_games_names_are_read_from_its_table(self):
        self.write("names.csv", 'ID,Name_lang\n1,"Word of Recall (OLD)"\n2,"Say ""Hi"", now"\n')
        self.assertEqual({1: "Word of Recall (OLD)", 2: 'Say "Hi", now'}, generator.game_names(self.root / "names.csv"))
        for broken in ("", "<html>\n", "Name_lang,ID\nx,1\n", "ID,Title_lang\n1,x\n"):
            self.write("names.csv", broken)
            self.assertEqual({}, generator.game_names(self.root / "names.csv"))

    def test_a_renamed_spell_keeps_its_new_name_after_the_season(self):
        self.write("voice/Tools/spells-mid-dung.txt", "1303488\tOld Maul\n")
        self.assertEqual((["1303488\tSavage Maul"], []), self.dungeon())
        later = "12.2.0.72000"
        self.assertEqual(([], []), self.dungeon(build=later))
        self.assertEqual((["1303488\tSavage Maul"], []),
                         self.dungeon(build=later, tracked="1303488\tSavage Maul\n"))

    def test_a_spell_leaves_the_list_once_the_voice_pack_has_it(self):
        self.write("voice/Tools/spells-mid-dung.txt", "1310738\tToxic Womb\n")
        self.assertEqual(["1310763\tFester Burst"], self.entries())

    def test_a_next_patch_module_waits_for_its_build(self):
        self.write("bigwigs/Abyss/Ulatek.lua", "if not BigWigsLoader.isNext then return end\n" + MODULE)
        self.write("bigwigs/Loader.lua", LOADER.replace("120200", "120205"))
        self.write("bigwigs/Abyss/BigWigs_Abyss.toc", TOC + "Live.lua\n")
        self.write("bigwigs/Abyss/Live.lua", 'BigWigs:NewBoss("Live")\nself:PlaySound(1292188, "info")\n')
        self.assertEqual([], self.entries("12.2.0.72000"))
        self.assertEqual(2, len(self.entries("12.2.5.72000")))

    def test_two_modules_announcing_one_spell_list_it_once(self):
        self.write("bigwigs/Abyss/BigWigs_Abyss.toc", TOC + "Second.lua\n")
        self.write("bigwigs/Abyss/Second.lua", MODULE.replace("Ula'tek", "Second"))
        self.assertEqual(2, len(self.entries()))
        self.assertNotIn("; Boss: Second", self.generate()[0])

    def test_a_world_boss_addon_counts(self):
        self.write("bigwigs/Abyss/BigWigs_Abyss.toc", TOC.replace("LoadOn-InstanceId", "LoadOn-WorldBoss"))
        self.assertEqual(2, len(self.entries()))

    def test_journal_ids_are_negative(self):
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("1310738", "-31766"))
        self.assertEqual(["-31766\tToxic Womb", "1310763\tFester Burst"], self.entries())
        self.write("voice/Tools/spells-mid-raid.txt", "-31766\tToxic Womb\n1292188\tCaustic Waves\n")
        self.assertEqual(["1310763\tFester Burst"], self.entries())

    def assert_refused(self, message, build="12.1.7.71586"):
        with self.assertRaisesRegex(generator.UpstreamShapeError, message):
            self.generate(build)

    def assert_left_out(self, message, *entries, tracked=""):
        """One unreadable line costs only itself, and is reported."""
        text, refused = self.generate(tracked=tracked)
        self.assertEqual(list(entries), self.spells(text))
        self.assertEqual(1, len(refused), refused)
        self.assertRegex(refused[0], message)

    def test_a_key_known_only_at_runtime_is_left_out(self):
        self.write("bigwigs/Abyss/Ulatek.lua",
                   MODULE.replace('PlaySound(1310738,', "PlaySound(args.spellId,"))
        self.assert_left_out("Ulatek.lua.*args.spellId", "1310763\tFester Burst")

    def test_an_unreadable_line_never_drops_a_tracked_spell(self):
        kept = ("1310738\tToxic Womb", "1310763\tFester Burst")
        for module in (MODULE.replace('PlaySound(1310738,', "PlaySound(args.spellId,"),
                       MODULE.replace("Toxic Womb", "Toxic/Womb"),
                       MODULE.replace('PlaySound(1310738,', "PlaySound(args.spellId,")
                       .replace("1310738, -- Toxic Womb", "1310738,")):
            with self.subTest():
                self.write("bigwigs/Abyss/Ulatek.lua", module)
                text, refused = self.generate(tracked="1310738\tToxic Womb\n")
                self.assertCountEqual(kept, self.spells(text))
                self.assertTrue(refused)

    def test_notes_after_a_name_are_not_spoken(self):
        for comment in ("Toxic Womb (1287265)", "Toxic Womb [Stage 1 Only]", "Toxic Womb,",
                        'Toxic Womb ,"CASTBAR", "CASTBAR_COUNTDOWN"}', "Toxic Womb  "):
            with self.subTest(comment):
                self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("Toxic Womb", comment))
                self.assertIn("1310738\tToxic Womb", self.entries())

    def test_a_comment_that_is_not_a_name_is_left_out(self):
        for name in ("Toxic=wuːm Womb", "<break/>", "???", "Light/Void Dive", "Zanzil's (Blue) Resurrection Elixir",
                     "Voidblade Ambush, using 1227048 as 1227049 has no good tooltip info",
                     "Haywire -- XXX Check this", "Toxic Womb TODO", "This one is only here for the sound"):
            with self.subTest(name):
                self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("Toxic Womb", name))
                self.assert_left_out("1310738", "1310763\tFester Burst")

    def test_a_boss_name_cannot_add_entries(self):
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace('"Ula\'tek"', '"B\n../../x\tEvil\n; "'))
        self.assert_refused("no boss modules")

    def test_addons_without_bosses_are_ignored(self):
        self.write("bigwigs/Core/BigWigs_Core.toc", "## Title: BigWigs [Core]\nBossPrototype.lua\n")
        self.write("bigwigs/Core/BossPrototype.lua", '-- BigWigs:NewBoss("x")\nself:PlaySound(key, sound)\n')
        self.assertEqual(2, len(self.entries()))

    def test_a_missing_spell_without_a_name_is_left_out(self):
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace(" -- Toxic Womb", ""))
        self.assert_left_out("1310738", "1310763\tFester Burst")

    def test_a_changed_layout_is_refused(self):
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("NewBoss", "NewModule"))
        self.assert_refused("no boss modules")

    def test_a_renamed_sound_call_is_refused(self):
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace(":PlaySound(", ":PlayAlert("))
        self.assert_refused("plays a sound")

    def test_a_voice_pack_that_caught_up_empties_the_list(self):
        self.write("voice/Tools/spells-mid-raid.txt", "1292188\tCaustic Waves\n1310738\tToxic Womb\n1310763\tFester Burst\n")
        self.assertEqual([], self.entries())

    def test_an_empty_voice_list_is_refused(self):
        self.write("voice/Tools/spells-mid-raid.txt", "; nothing\n")
        self.assert_refused("spells")

    def test_a_guard_without_a_threshold_is_refused(self):
        self.write("bigwigs/Loader.lua", "")
        self.write("bigwigs/Abyss/Ulatek.lua", "if not BigWigsLoader.isNext then return end\n" + MODULE)
        self.assert_refused("isNext")

    def test_a_file_the_toc_names_but_the_checkout_lacks_is_refused(self):
        self.write("bigwigs/Abyss/BigWigs_Abyss.toc", TOC + "Gone.lua\n")
        self.assert_refused("Gone.lua")

    def dungeon(self, module=DUNGEON, build="12.1.7.71586", tracked=""):
        """The Kings' Rest entries, and what was left out."""
        self.write("littlewigs/BfA/KingsRest/Dazar.lua", module)
        text, refused = self.generate(build, tracked)
        return [line for line in self.spells(text) if not line.startswith("1310")], refused

    def test_a_returning_dungeon_lists_only_what_the_live_client_announces(self):
        self.assertEqual((["1303488\tSavage Maul"], []), self.dungeon())
        self.assertIn("; Zone: Kings' Rest\n", self.generate()[0])

    def test_a_logged_spell_is_found_through_its_handler(self):
        both = DUNGEON.replace('"SavageMaul", 1303488)', '"SavageMaul", 1303488, 1303115)')
        self.assertEqual((["1303488\tSavage Maul", "1303115\tAerial Smash"], []), self.dungeon(both))

    def test_a_handler_registered_without_spell_ids_is_reported(self):
        entries, refused = self.dungeon(DUNGEON.replace('"SavageMaul", 1303488)', '"SavageMaul", unpack(ids))'))
        self.assertEqual([], entries)
        self.assertEqual(1, len(refused), refused)
        self.assertIn("SavageMaul, registered", refused[0])

    def test_a_next_patch_branch_waits_for_its_build(self):
        module = DUNGEON.replace("mod:Retail()", "BigWigsLoader.isNext").replace("1762", "1195")
        self.write("littlewigs/WoD/IronDocks/Skulloc.lua", module)
        self.assertNotIn("1303488\tSavage Maul", self.entries())
        self.assertIn("1303488\tSavage Maul", self.entries("12.2.0.72000"))

    def test_the_other_branch_of_a_version_check_is_read_before_the_patch(self):
        module = DUNGEON.replace("mod:Retail()", "BigWigsLoader.isNext").replace(
            "1303488, -- Savage Maul", "1303488, -- Later").replace(
            "\nend\nfunction mod:BladeCombo", """
else -- XXX remove in 12.2
	function mod:GetOptions()
		return {
			1303488, -- Sooner
		}
	end
	function mod:OnBossEnable()
		self:Log("SPELL_CAST_START", "SavageMaul", 1303488)
	end
end
function mod:BladeCombo""")
        self.assertEqual((["1303488\tSooner"], []), self.dungeon(module))

    def test_a_dungeon_outside_the_season_adds_nothing_and_keeps_what_it_has(self):
        later = "12.2.0.72000"
        self.assertEqual(([], []), self.dungeon(build=later))
        both = DUNGEON.replace('"SavageMaul", 1303488)', '"SavageMaul", 1303488, 1303115)')
        self.assertEqual((["1303488\tSavage Maul"], []),
                         self.dungeon(both, later, "1303488\tSavage Maul\n"))
        self.write("voice/Tools/spells-mid-dung.txt", "1303488\tSavage Maul\n")
        self.assertEqual(([], []), self.dungeon(build=later, tracked="1303488\tSavage Maul\n"))

    def test_a_past_dungeon_never_fails_the_check(self):
        for module in (DUNGEON.replace("1303115, --", "aerialSmash, --"),
                       DUNGEON.replace(" -- Savage Maul", "")):
            with self.subTest():
                self.assertEqual((["1303488\tSavage Maul"], []),
                                 self.dungeon(module, "12.2.0.72000", "1303488\tSavage Maul\n"))

    def test_an_unreadable_option_in_a_returning_dungeon_is_reported(self):
        for option in ("savageMaul,", "mod:Retail() and 1303488 or nil,", "1303115, 1303488,"):
            with self.subTest(option):
                module = DUNGEON.replace("1303488, -- Savage Maul", f"{option} -- Savage Maul")
                for tracked, kept in (("", []), ("1303488\tSavage Maul\n", ["1303488\tSavage Maul"])):
                    entries, refused = self.dungeon(module, tracked=tracked)
                    self.assertEqual(kept, entries)
                    self.assertEqual(1, len(refused), refused)
                    self.assertIn(option.split()[0], refused[0])

    def test_a_doubtful_option_never_renames_or_adds_a_spell(self):
        """A partial list is still recorded, so a name beside two spells must reach neither."""
        for source, tracked, kept in ((DUNGEON, "1303488\tSavage Maul\n", ["1303488\tSavage Maul"]), (DUNGEON, "", [])):
            with self.subTest(tracked=tracked):
                entries, refused = self.dungeon(
                    source.replace("1303488, -- Savage Maul", "1303488, 1303115, -- Gale Force"), tracked=tracked)
                self.assertEqual(kept, entries)
                self.assertEqual(1, len(refused), refused)
        self.dungeon()
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("1310738, -- Toxic Womb", "1310738, 1111, -- Wrong"))
        self.assert_left_out("cannot read: 1310738, 1111,", "1310738\tToxic Womb", "1303488\tSavage Maul",
                             tracked="1310738\tToxic Womb\n")

    def test_an_option_list_opened_another_way_is_reported(self):
        for opening in ("return { 1303115,", "return{", "local options = {"):
            with self.subTest(opening):
                head, _, tail = DUNGEON.rpartition("return {")
                entries, refused = self.dungeon(head + opening + tail)
                self.assertEqual([], entries)
                self.assertEqual(1, len(refused), refused)

    def test_a_module_the_live_client_leaves_early_is_skipped(self):
        for check, entries, problems in (("BigWigsLoader.isNext", ["1303488\tSavage Maul"], 0),
                                         ("not BigWigsLoader.isNext", [], 0),
                                         ("mod:Retail()", [], 0), ("mod:Mists()", [], 1),
                                         ("not mod", ["1303488\tSavage Maul"], 0)):
            with self.subTest(check):
                listed, refused = self.dungeon(f"if {check} then return end\n" + DUNGEON)
                self.assertEqual((entries, problems), (listed, len(refused)))

    def test_toggles_among_the_options_are_not_reported(self):
        module = DUNGEON.replace("\t\t\t1303488, --", '\t\t\t"stages",\n\t\t\t{autotalk, "SAY"},\n\t\t\t{1303488, "TANK"}, --')
        module = module.replace("function mod:GetOptions", "local autotalk = mod:AddAutoTalkOption(true)\nfunction mod:GetOptions", 1)
        self.assertEqual((["1303488\tSavage Maul"], []), self.dungeon(module))

    def test_another_clients_branch_is_ignored(self):
        classic = DUNGEON + DUNGEON.split("\nend\n", 2)[2].split("\nfunction mod:BladeCombo")[0].replace(
            "mod:Retail()", "mod:Classic()").replace("1303488", "74670").replace("Savage Maul", "Blitz") + "\n"
        self.assertIn("if mod:Classic() then", classic)
        self.assertEqual((["1303488\tSavage Maul"], []), self.dungeon(classic))

    def test_a_negated_version_check_is_read(self):
        for check in ("not mod:Classic()", "not BigWigsLoader.isNext"):
            with self.subTest(check):
                self.assertEqual((["1303488\tSavage Maul"], []),
                                 self.dungeon(DUNGEON.replace("mod:Retail()", check)))

    def test_an_unreadable_version_check_adds_nothing_and_keeps_what_is_tracked(self):
        for check in ("mod:Mists()", "mod:Vanilla() or mod:Retail()",
                      "mod:Classic() then\nelseif mod:Retail()"):
            for tracked, kept in (("", []), ("1303488\tSavage Maul\n", ["1303488\tSavage Maul"])):
                with self.subTest(check, tracked=tracked):
                    entries, refused = self.dungeon(DUNGEON.replace("mod:Retail()", check), tracked=tracked)
                    self.assertEqual(kept, entries)
                    self.assertEqual(1, len(refused), refused)
                    self.assertIn(check.rpartition("elseif ")[2], refused[0])

    def test_a_module_for_several_dungeons_counts_once_one_is_in_season(self):
        shared = DUNGEON.replace("1762, 2172", "{1762, 1195}")
        self.write("littlewigs/LittleWigs.toc", LITTLEWIGS_TOC + "Trash.lua\n")
        self.write("littlewigs/Trash.lua", shared)
        self.assertIn("1303488\tSavage Maul", self.entries())
        self.write("littlewigs/Trash.lua", shared.replace("{1762, 1195}", "{1195, 9999}"))
        self.assertNotIn("1303488\tSavage Maul", self.entries())
        for constant in ("seasonDungeons", "SETHRALISS, 2142", "INSTANCE_1195, 2142"):
            self.write("littlewigs/Trash.lua", shared.replace("{1762, 1195}", constant))
            self.assert_left_out("Trash.lua.*instance", "1310738\tToxic Womb", "1310763\tFester Burst")

    def test_a_shared_module_does_not_stand_in_for_a_missing_dungeon(self):
        self.write("littlewigs/LittleWigs.toc", "Trash.lua\n")
        self.write("littlewigs/Trash.lua", DUNGEON.replace("1762, 2172", "{1762, 1195}"))
        self.assert_refused("no modules for Kings' Rest")

    def test_a_logged_key_outside_a_handler_is_reported(self):
        entries, refused = self.dungeon(DUNGEON + "local function hit(self, args)\n\tself:PlaySound(args.spellId)\nend\n")
        self.assertEqual(["1303488\tSavage Maul"], entries)
        self.assertEqual(1, len(refused), refused)
        self.assertIn("outside a handler", refused[0])

    def test_punctuation_in_a_dungeon_name_is_read(self):
        for dungeon in ("Ara-Kara, City of Echoes", "The MOTHERLODE!!"):
            with self.subTest(dungeon):
                self.write("bigwigs/Loader.lua", LOADER.replace("Kings' Rest", dungeon))
                self.assertEqual((["1303488\tSavage Maul"], []), self.dungeon())
                self.assertIn(f"; Zone: {dungeon}\n", self.generate()[0])

    def test_a_played_key_missing_from_the_options_is_reported(self):
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("\t\t1310738, -- Toxic Womb\n", ""))
        self.assert_left_out("1310738", "1310763\tFester Burst")

    def test_a_season_that_cannot_be_read_is_refused(self):
        for loader, message in ((LOADER.replace("currentSeason", "season"), "no dungeons"),
                                (LOADER.replace("-- Kings' Rest", ""), "oddly"),
                                (LOADER.replace("[1762]", "[9999]"), "no modules for Kings' Rest")):
            with self.subTest(message):
                self.write("bigwigs/Loader.lua", loader)
                self.assert_refused(message)

    def test_the_exit_code_tells_a_partial_list_from_none(self):
        self.write("tracked.txt", "; none\n")
        self.write("names.csv", "ID,Name_lang\n1,Word\n")
        output = self.root / "new.txt"

        def run():
            output.unlink(missing_ok=True)
            return subprocess.run(
                [sys.executable, str(REPOSITORY_ROOT / "scripts/generate_bigwigs_pending_spells.py"),
                 "--bigwigs", str(self.root / "bigwigs"),
                 "--littlewigs", str(self.root / "littlewigs"), "--voice", str(self.root / "voice"),
                 "--build", "12.1.7.71586", "--tracked", str(self.root / "tracked.txt"),
                 "--names", str(self.root / "names.csv"),
                 "--output", str(output)], capture_output=True, text=True).returncode

        self.assertEqual((0, True), (run(), output.exists()))
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("Toxic Womb", "Toxic/Womb"))
        self.assertEqual((3, True), (run(), output.exists()))
        self.write("bigwigs/Abyss/Ulatek.lua", "")
        self.assertEqual((1, False), (run(), output.exists()))


if __name__ == "__main__":
    unittest.main()
