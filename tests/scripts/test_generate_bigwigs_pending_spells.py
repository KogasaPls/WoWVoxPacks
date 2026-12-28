import importlib.util
import tempfile
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location(
    "generate_bigwigs_pending_spells", REPOSITORY_ROOT / "scripts/generate_bigwigs_pending_spells.py")
generator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(generator)

LOADER = "\tpublic.isNext = build >= 120200\n"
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


class GenerateBigWigsPendingSpellsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.write("voice/Tools/spells-mid-raid.txt", "; Boss: Ula'tek\n1292188\tCaustic Waves\n")
        self.write("bigwigs/Loader.lua", LOADER)
        self.write("bigwigs/Abyss/BigWigs_Abyss.toc", TOC)
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE)
        self.write("bigwigs/Abyss/!Options.lua", "")

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def generate(self, build="12.1.7.71586"):
        return generator.generate(self.root / "bigwigs", self.root / "voice", build)

    def entries(self, build="12.1.7.71586"):
        return [line for line in self.generate(build).splitlines() if line and not line.startswith(";")]

    def test_lists_announced_spells_the_voice_pack_lacks_in_option_order(self):
        self.assertEqual(["1310738\tToxic Womb", "1310763\tFester Burst"], self.entries())
        self.assertIn("; Zone: The Venomous Abyss\n", self.generate())
        self.assertIn("; Boss: Ula'tek\n", self.generate())

    def test_a_spell_leaves_the_list_once_the_voice_pack_has_it(self):
        self.write("voice/Tools/spells-mid-dung.txt", "1310738\tToxic Womb\n")
        self.assertEqual(["1310763\tFester Burst"], self.entries())

    def test_a_next_patch_module_waits_for_its_build(self):
        self.write("bigwigs/Abyss/Ulatek.lua", "if not BigWigsLoader.isNext then return end\n" + MODULE)
        self.assertEqual([], self.entries())
        self.assertEqual(2, len(self.entries("12.2.0.72000")))

    def test_two_modules_announcing_one_spell_list_it_once(self):
        self.write("bigwigs/Abyss/BigWigs_Abyss.toc", TOC + "Second.lua\n")
        self.write("bigwigs/Abyss/Second.lua", MODULE.replace("Ula'tek", "Second"))
        self.assertEqual(2, len(self.entries()))
        self.assertNotIn("; Boss: Second", self.generate())

    def assert_refused(self, message, build="12.1.7.71586"):
        with self.assertRaisesRegex(generator.UpstreamShapeError, message):
            self.generate(build)

    def test_a_key_known_only_at_runtime_is_refused(self):
        self.write("bigwigs/Abyss/Ulatek.lua",
                   MODULE.replace('PlaySound(1310738,', "PlaySound(args.spellId,"))
        self.assert_refused("Ulatek.lua.*args.spellId")

    def test_notes_after_a_name_are_not_spoken(self):
        for comment in ("Toxic Womb (1287265)", "Toxic Womb [Stage 1 Only]", "Toxic Womb,",
                        'Toxic Womb ,"CASTBAR", "CASTBAR_COUNTDOWN"}', "Toxic Womb  "):
            with self.subTest(comment):
                self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("Toxic Womb", comment))
                self.assertIn("1310738\tToxic Womb", self.entries())

    def test_a_name_that_would_not_be_spoken_as_written_is_refused(self):
        for name in ("Toxic=wuːm Womb", "<break/>", "???"):
            with self.subTest(name):
                self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("Toxic Womb", name))
                self.assert_refused("1310738")

    def test_addons_without_bosses_are_ignored(self):
        self.write("bigwigs/Core/BigWigs_Core.toc", "## Title: BigWigs [Core]\nBossPrototype.lua\n")
        self.write("bigwigs/Core/BossPrototype.lua", '-- BigWigs:NewBoss("x")\nself:PlaySound(key, sound)\n')
        self.assertEqual(2, len(self.entries()))

    def test_a_missing_spell_without_a_name_is_refused(self):
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace(" -- Toxic Womb", ""))
        self.assert_refused("1310738")

    def test_a_changed_layout_is_refused(self):
        self.write("bigwigs/Abyss/Ulatek.lua", MODULE.replace("NewBoss", "NewModule"))
        self.assert_refused("no boss modules")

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


if __name__ == "__main__":
    unittest.main()
