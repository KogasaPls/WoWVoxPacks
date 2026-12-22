import importlib.util
import tempfile
import unittest
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location(
    "check_nsrt_tts_coverage", REPOSITORY_ROOT / "scripts/check_nsrt_tts_coverage.py")
checker = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(checker)


ALERTS = '''
local _, NSI = ...
NSI.InitializeAlerts[1] = function(self)
    local data = {internalID = "Taunts", text = "Taunt", TTS = true, dur = 3,
        isConditional = {text = "This Alert only shows if you have threat on boss1."},
    }
    self:AddEncounterAlert(data)
    data.internalID, data.text = "Breath", "Breath"
    self:AddEncounterAlert(data)

    local data = {internalID = "Displayed", text = "Drop-Pool", TTS = false, dur = 6}
    self:AddEncounterAlert(data)

    local data = {internalID = "Overridden", text = "Stack Up", TTS = "Stack", dur = 6}
    self:AddEncounterAlert(data)

    local data = {internalID = "Unset", text = "Displayed Only", TTS = nil, dur = 4}
    self:AddEncounterAlert(data)

    local markers = {"Star", "Cross"}
    for i = 1, 2 do
        local data = {internalID = "Mark", text = "Soak {rt1}", TTS = "Soak "..markers[i]}
        self:AddEncounterAlert(data)
    end

    Soak.TTS = subgroup <= 2 and NSI:EncounterAlertLoc("Soak") or NSI:EncounterAlertLoc("Don't soak")

    local TTS = NSI:EncounterAlertLoc("Go to ")..NSI:EncounterAlertLoc(pos)
    Alert.TTS, Alert.text = TTS, text
end
'''

SPECIAL_DISPLAY_WITHOUT_TTS = '''
    local data = {internalID = "WavesLine", text = "", isSpecialDisplay = true}
    self:AddEncounterAlert(data)
'''

SETTING_COPIES = '''
    local data = {internalID = "TransitionSoaks", text = "Soak", TTS = false, dur = 8}
    self:AddEncounterAlert(data)
    local diffData = NSRT.EncounterAlerts[encID][id]
    local transitionSoakAlert = diffData and diffData.TransitionSoaks
    local overriddenAlert = diffData and diffData.Overridden
    local info = self:CreateReminder({
        text = transitionSoakAlert.text.." {rt"..marker.."}",
        TTS = transitionSoakAlert.TTS,
        TTSTimer = transitionSoakAlert.TTSTimer,
    }, true)
    local info = self:CreateReminder({
        text = "Stack Up",
        TTS = overriddenAlert.TTS,
    }, true)
'''

INLINE_ALERTS = '''
    self:AddEncounterAlert({group = "G", internalID = "Inline", text = "Inline Text", encID = encID, TTS = true, dur = 6,
        phaseTimers = {[16] = {[1] = {1.0, 2.0}}},
        isConditional = {text = "Phase Label"},
    })
    self:AddEncounterAlert({internalID = "InlineLoc", text = "Bait End", TTS = self:EncounterAlertLoc("Move"), dur = 2})
    self:AddEncounterAlert({internalID = "InlineSilent", text = "Transition Puzzle", TTS = false, dur = 6})
    self:AddEncounterAlert({internalID = "InlineSpecial", text = "Oracle Left", TTS = false, isSpecialDisplay = true})
'''

BOOLEAN_TTS = '''
    local function ShowDirection(alert, isRight, speakAfter)
        local text = self:Loc(isRight and "Right" or "Left")
        local reminder = CopyTable(alert)
        reminder.text = text
        reminder.TTS = not speakAfter and alert.DirectionTTS ~= false
        if speakAfter then reminder.countdown = false end
        if speakAfter then
            self:PlayReminderSound({TTS = text})
        end
    end
'''

DIRECT_CALLS = '''
function NSAPI:TTS(sound, voice) -- NSAPI:TTS("Bait Frontal")
end
function NSI:PlayReminderSound(info, default)
end
local function ready()
    NSAPI:TTS("Soulstone")
    NSAPI:TTS("Rebuff "..name)
    NSAPI:TTS(info.text)
end
'''


def write_source(directory, alerts=ALERTS, direct=DIRECT_CALLS):
    root = Path(directory)
    alerts_dir = root / "NorthernSkyRaidTools" / "EncounterAlerts" / "Season"
    alerts_dir.mkdir(parents=True)
    (alerts_dir / "Boss.lua").write_text(alerts, encoding="utf-8")
    (root / "NorthernSkyRaidTools" / "Functions.lua").write_text(direct, encoding="utf-8")
    locales = root / "NorthernSkyRaidTools" / "Locales"
    locales.mkdir()
    (locales / "enUS.lua").write_text(
        'L["Right"] = "Right"\nL["Left"] = true\nL["TOPLEFT"] = "Top Left"\n', encoding="utf-8")
    return root


class CollectSpokenTests(unittest.TestCase):
    def collect(self, **kwargs):
        with tempfile.TemporaryDirectory() as directory:
            return checker.collect_spoken(write_source(directory, **kwargs))

    def test_an_alert_speaks_its_text(self):
        spoken, _ = self.collect()
        self.assertEqual(1, spoken["Taunt"])

    def test_a_reused_table_speaks_the_reassigned_text(self):
        spoken, _ = self.collect()
        self.assertEqual(1, spoken["Breath"])

    def test_tts_false_speaks_nothing(self):
        """The alert still displays its text, so a plain grep overstates the gap."""
        spoken, _ = self.collect()
        self.assertNotIn("Drop-Pool", spoken)

    def test_a_string_tts_wins_over_the_text(self):
        spoken, _ = self.collect()
        self.assertIn("Stack", spoken)
        self.assertNotIn("Stack Up", spoken)

    def test_a_nested_conditional_description_is_not_a_callout(self):
        spoken, _ = self.collect()
        self.assertNotIn("This Alert only shows if you have threat on boss1.", spoken)

    def test_a_literal_call_outside_the_alerts_counts(self):
        spoken, _ = self.collect()
        self.assertEqual(1, spoken["Soulstone"])

    def test_a_call_in_a_comment_is_not_a_callout(self):
        spoken, _ = self.collect()
        self.assertNotIn("Bait Frontal", spoken)

    def test_a_concatenated_call_is_reported_as_unmatchable(self):
        _, composed = self.collect()
        self.assertIn("Rebuff ", [f for site in composed for f in site.fragments])

    def test_a_late_tts_assignment_on_any_receiver_is_read(self):
        """Five encounters swap speech through a local that is not named data."""
        spoken, _ = self.collect()
        self.assertEqual(1, spoken["Don't soak"])
        self.assertEqual(1, spoken["Soak"])

    def test_a_concatenated_tts_field_is_reported_not_counted_as_its_prefix(self):
        """Recording the prefix would report a string as covered that never plays."""
        spoken, composed = self.collect()
        self.assertNotIn("Soak Star", spoken)
        self.assertTrue(any("Soak " in site.fragments for site in composed))

    def test_a_concatenated_local_is_reported_rather_than_read_as_its_prefix(self):
        spoken, composed = self.collect()
        self.assertNotIn("Go to ", spoken)
        self.assertTrue(any("Go to " in site.fragments for site in composed))

    def test_tts_nil_speaks_nothing(self):
        """PlayReminderSound gates on `if info.TTS`, so nil is silent like false."""
        spoken, _ = self.collect()
        self.assertNotIn("Displayed Only", spoken)

    def test_only_a_special_display_may_omit_tts(self):
        spoken, _ = self.collect(alerts=ALERTS + SPECIAL_DISPLAY_WITHOUT_TTS)
        self.assertNotIn("WavesLine", spoken)

        with self.assertRaises(checker.UpstreamShapeError):
            self.collect(alerts=ALERTS + '''
                local data = {internalID = "Ordinary", text = "Speak by default"}
                self:AddEncounterAlert(data)
            ''')

    def test_a_copied_setting_speaks_only_what_its_alert_declared(self):
        """Ulatek's transition reminders copy TTS off an alert declared silent."""
        spoken, composed = self.collect(alerts=ALERTS + SETTING_COPIES)
        self.assertNotIn("Soak {rt1}", spoken)
        self.assertEqual(1, spoken["Stack"])
        self.assertNotIn("Stack Up", spoken)
        self.assertFalse(any(" {rt" in fragment for site in composed for fragment in site.fragments))

    def test_a_setting_copied_from_a_true_alert_refuses_to_guess(self):
        """With TTS true the copy speaks its own text, which nothing here reads yet."""
        with self.assertRaisesRegex(checker.UpstreamShapeError, "declared true"):
            self.collect(alerts=ALERTS + SETTING_COPIES + '''
                local tauntAlert = diffData and diffData.Taunts
                local info = self:CreateReminder({
                    text = "Taunt now",
                    TTS = tauntAlert.TTS,
                }, true)
            ''')

    def test_a_setting_copied_from_an_unknown_alert_refuses_to_guess(self):
        with self.assertRaisesRegex(checker.UpstreamShapeError, "holding no string"):
            self.collect(alerts=ALERTS + "\n    Alert.TTS = otherAlert.TTS\n")

    def test_a_copied_setting_answers_for_every_binding_of_its_name(self):
        """Encounter files reuse `alert` across functions and scopes, which a line scan cannot follow."""
        reminder = '''
                local info = self:CreateReminder({
                    text = "Taunt now",
                    TTS = alert.TTS,
                })
        '''
        for bindings in (
                "local alert = diffData and diffData.TransitionSoaks\nlocal alert = diffData and diffData.Taunts",
                "local alert = diffData and diffData.Taunts\nlocal alert = diffData and diffData.TransitionSoaks",
                "local other, alert = diffData.TransitionSoaks, diffData.Taunts"):
            with self.assertRaisesRegex(checker.UpstreamShapeError, "declared true"):
                self.collect(alerts=ALERTS + SETTING_COPIES + bindings + reminder)

        for bindings in (
                "local alert = diffData and diffData.TransitionSoaks\nalert = somethingElse",
                "local alert, other = diffData.TransitionSoaks"):
            with self.assertRaisesRegex(checker.UpstreamShapeError, "holding no string"):
                self.collect(alerts=ALERTS + SETTING_COPIES + bindings + reminder)

        with self.assertRaisesRegex(checker.UpstreamShapeError, "declared true"):
            self.collect(alerts=ALERTS + SETTING_COPIES
                         + "local alert = diffData and diffData.TransitionSoaks or diffData.Taunts" + reminder)

    def test_a_copied_setting_refuses_a_name_bound_where_the_scan_cannot_read(self):
        """A parameter or loop variable named like a readable silent local must not inherit its silence."""
        silent = "local alert = diffData and diffData.TransitionSoaks\n"
        reminder = "local info = self:CreateReminder({\n    text = \"Adds incoming\",\n    TTS = alert.TTS,\n})\n"
        for hidden in (
                "local function remind(alert)\n" + reminder + "end\n",
                "local function remind(self,\n    alert)\n" + reminder + "end\n",
                "for _, alert in pairs(diffData) do\n" + reminder + "end\n",
                "if late then alert = diffData.Taunts end\n" + reminder,
                "if late then x = 1 else alert = diffData.Taunts end\n" + reminder,
                "repeat alert = diffData.Taunts until done\n" + reminder,
                "C_Timer.After(1, function() alert = diffData.Taunts end)\n" + reminder,
                "do local alert = diffData.Taunts end\n" + reminder):
            with self.assertRaisesRegex(checker.UpstreamShapeError, "holding no string"):
                self.collect(alerts=ALERTS + SETTING_COPIES + silent + hidden)

        spoken, _ = self.collect(alerts=ALERTS + SETTING_COPIES
                                 + "local alert = diffData and diffData.TransitionSoaks\n"
                                 + "if alert == nil then return end\n" + reminder)
        self.assertNotIn("Adds incoming", spoken)
        self.assertNotIn("Taunt now", spoken)

    def test_an_unreadable_tts_expression_refuses_to_guess(self):
        with self.assertRaises(checker.UpstreamShapeError):
            self.collect(alerts=ALERTS + "\n    Alert.TTS = SomeTable[index]\n")

    def test_an_unparsed_source_is_an_error_rather_than_full_coverage(self):
        with self.assertRaises(checker.UpstreamShapeError):
            self.collect(alerts="-- nothing here\n")

    def test_an_inline_alert_table_is_read(self):
        """Season 3 passes its alert tables straight to AddEncounterAlert."""
        spoken, _ = self.collect(alerts=ALERTS + INLINE_ALERTS)
        self.assertEqual(1, spoken["Inline Text"])
        self.assertEqual(1, spoken["Move"])
        self.assertNotIn("Bait End", spoken)
        self.assertNotIn("Transition Puzzle", spoken)
        self.assertNotIn("Oracle Left", spoken)
        self.assertNotIn("Phase Label", spoken)

    def test_an_inline_alert_without_tts_refuses_to_guess(self):
        with self.assertRaisesRegex(checker.UpstreamShapeError, "declares no TTS field"):
            self.collect(alerts=ALERTS + '\n    self:AddEncounterAlert({internalID = "Bare", text = "Bare"})\n')

    def test_an_appended_localised_tts_refuses_to_guess(self):
        with self.assertRaisesRegex(checker.UpstreamShapeError, "localised TTS"):
            self.collect(alerts=ALERTS + '\n    self:AddEncounterAlert({internalID = "Go", text = "Go", '
                         'TTS = self:EncounterAlertLoc("Go to ")..spot, dur = 2})\n')

    def test_a_copied_setting_reads_an_inline_alert(self):
        with self.assertRaisesRegex(checker.UpstreamShapeError, "declared true"):
            self.collect(alerts=ALERTS + INLINE_ALERTS + '''
                local inlineAlert = diffData and diffData.Inline
                local info = self:CreateReminder({
                    text = "Inline now",
                    TTS = inlineAlert.TTS,
                }, true)
            ''')

    def test_a_boolean_tts_speaks_the_text_it_was_given(self):
        """Kethrezar's slam direction sets TTS to a condition, so the reminder speaks its text."""
        spoken, _ = self.collect(alerts=ALERTS + BOOLEAN_TTS.replace("self:PlayReminderSound({TTS = text})", ""))
        self.assertEqual(1, spoken["Right"])
        self.assertEqual(1, spoken["Left"])

    def test_a_tts_that_is_not_a_bare_condition_is_not_a_boolean(self):
        for expression in ("enabled ~= false and alert.Callout",
                           "Callouts[isRight == true]",
                           "GetCallout(index > 2)"):
            with self.assertRaisesRegex(checker.UpstreamShapeError, "holding no string"):
                self.collect(alerts=ALERTS + f"\n    reminder.TTS = {expression}\n")

    def test_a_boolean_tts_on_a_reminder_not_copied_from_an_alert_refuses(self):
        built = BOOLEAN_TTS.replace("CopyTable(alert)", "{text = spellName}").replace(
            "self:PlayReminderSound({TTS = text})", "")
        with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
            self.collect(alerts=ALERTS + built)

    def test_a_statement_over_two_lines_refuses(self):
        with self.assertRaisesRegex(checker.UpstreamShapeError, "more than one line"):
            self.collect(alerts=ALERTS + "\n    reminder.TTS = alert.DirectionTTS ~= false\n        or alert.CustomCall\n")
        split_local = BOOLEAN_TTS.replace(
            'local text = self:Loc(isRight and "Right" or "Left")',
            'local text = isRight and "Right"\n            or spellName').replace(
            "self:PlayReminderSound({TTS = text})", "")
        with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
            self.collect(alerts=ALERTS + split_local)

    def test_a_value_that_may_not_be_a_literal_refuses(self):
        for value in ('isRight and "Right" or spellName', 'SpellNames[id] or "Spell"',
                      '("Soak %s"):format(n)', 'format("Soak %s", n)'):
            alerts = BOOLEAN_TTS.replace('self:Loc(isRight and "Right" or "Left")', value).replace(
                "self:PlayReminderSound({TTS = text})", "")
            with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
                self.collect(alerts=ALERTS + alerts)
            with self.assertRaisesRegex(checker.UpstreamShapeError, "PlayReminderSound"):
                self.collect(direct=DIRECT_CALLS + f"self:PlayReminderSound({{TTS = {value}}})\n")

    def test_a_quote_in_another_string_hides_no_binding(self):
        """A stray quote must not pair across lines and blank out a loop variable."""
        loop = ("local note = 'say \"hi'\n"
                "for _, alert in ipairs(list) do\n"
                "    local info = self:CreateReminder({\n        text = \"Hidden Callout\",\n"
                "        TTS = alert.TTS,\n    })\nend\n"
                "local alert = diffData and diffData.TransitionSoaks\n")
        with self.assertRaisesRegex(checker.UpstreamShapeError, "holding no string"):
            self.collect(alerts=ALERTS + SETTING_COPIES + loop)
        long_string = BOOLEAN_TTS.replace(
            "local function ShowDirection(alert, isRight, speakAfter)",
            "local s = [[ print('he said \"hi') ]]\n    local function ShowDirection(alert, text, speakAfter)").replace(
            "self:PlayReminderSound({TTS = text})", "")
        with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
            self.collect(alerts=ALERTS + long_string)

    def test_a_parenthesis_in_a_string_hides_no_binding(self):
        """Kethrezar's alert names carry parentheses ahead of their text fields."""
        spoken, _ = self.collect(alerts=ALERTS + INLINE_ALERTS.replace(
            'internalID = "Inline",', 'internalID = "Inline", name = "Domain (First Soak)",') + BOOLEAN_TTS)
        self.assertGreaterEqual(spoken["Right"], 1)

    def test_a_boolean_tts_refuses_a_text_it_cannot_read(self):
        unreadable = (
            BOOLEAN_TTS.replace("reminder.text = text", "reminder.text = SomeTable[index]"),
            BOOLEAN_TTS.replace("reminder.text = text\n", ""),
            BOOLEAN_TTS.replace("local text =", "local label =").replace(
                "reminder.text = text", 'reminder.text = label\n        if late then reminder.text = "Other" end'),
            BOOLEAN_TTS.replace("local text = self:Loc", "local text = prefix..self:Loc"),
            BOOLEAN_TTS.replace("local function ShowDirection(alert, isRight, speakAfter)",
                                "local function ShowDirection(alert, text, speakAfter)"),
        )
        for alerts in unreadable:
            with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
                self.collect(alerts=ALERTS + alerts.replace(
                    "self:PlayReminderSound({TTS = text})", ""))

    def test_a_tts_that_may_be_a_string_is_not_a_boolean(self):
        with self.assertRaisesRegex(checker.UpstreamShapeError, "holding no string"):
            self.collect(alerts=ALERTS + "\n    reminder.TTS = enabled ~= false or alert.TTS\n")

    def test_a_reminder_sound_table_speaks_its_tts(self):
        spoken, _ = self.collect(
            alerts=ALERTS + BOOLEAN_TTS,
            direct=DIRECT_CALLS + 'self:PlayReminderSound({TTS = "Spread"})\nself:PlayReminderSound(info)\n')
        self.assertEqual(1, spoken["Spread"])
        bare, _ = self.collect(alerts=ALERTS + BOOLEAN_TTS.replace("reminder.TTS = not speakAfter and alert.DirectionTTS ~= false\n", ""))
        self.assertEqual(1, bare["Right"])

    def test_a_boolean_tts_reads_only_its_own_function(self):
        """Another function's reminder text says nothing about this reminder's."""
        other = '''
    local function ShowSoak(alert)
        local reminder = CopyTable(alert)
        reminder.text = "Soak"
        self:CreateReminder(reminder)
    end
'''
        for this in (
                BOOLEAN_TTS.replace("CopyTable(alert)", "CopyTable(base)").replace(
                    "        reminder.text = text\n", ""),
                BOOLEAN_TTS.replace("local reminder = CopyTable(alert)",
                                    "local base, reminder = alert, {text = spellName}").replace(
                    "        reminder.text = text\n", ""),
                BOOLEAN_TTS.replace("reminder.text = text", "reminder.text, reminder.dur = spellName, 3"),
                BOOLEAN_TTS.replace("reminder.text = text", "if late then\n            reminder.text = text\n        end"),
                BOOLEAN_TTS.replace("reminder.text = text", "reminder.text = isRight and \"Right\"\n            or spellName"),
                BOOLEAN_TTS.replace("local reminder = CopyTable(alert)\n", ""),
                BOOLEAN_TTS.replace("local function ShowDirection(alert, isRight, speakAfter)",
                                    "local function ShowDirection(reminder, isRight, speakAfter)").replace(
                    "        local reminder = CopyTable(alert)\n", "")):
            with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
                self.collect(alerts=ALERTS + other + this.replace("self:PlayReminderSound({TTS = text})", ""))

    def test_a_boolean_tts_refuses_a_reminder_touched_after_its_text(self):
        """Each of these leaves a readable `reminder.text = text` that a looser scan would trust."""
        for after in ("if late then reminder = other end",
                      "reminder.text, reminder.dur = spellName, 3",
                      "local other, reminder = 1, {text = spellName}"):
            alerts = BOOLEAN_TTS.replace("reminder.text = text", "reminder.text = text\n        " + after)
            with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
                self.collect(alerts=ALERTS + alerts.replace("self:PlayReminderSound({TTS = text})", ""))

    def test_code_inside_a_long_string_is_not_read(self):
        spoken, _ = self.collect(alerts=ALERTS + '''
            local usage = [[
                self:AddEncounterAlert({internalID = "Doc", text = "In Docs", TTS = true})
            ]]
        ''')
        self.assertNotIn("In Docs", spoken)

    def test_a_helper_table_with_a_variable_internal_id_is_read(self):
        """One edit to Gemellus Prime's helper call must not lose Pushback again."""
        spoken, _ = self.collect(alerts=ALERTS + '''
            AddTimelineAlert(self, {
                group = "G", internalID = pulse.id,
                text = "Push in: %p", TTS = self:EncounterAlertLoc("Pushback"), dur = 2,
            })
        ''')
        self.assertIn("Pushback", spoken)

    def test_a_copy_closed_before_the_tts_does_not_answer_for_it(self):
        """The TTS here sets the file-level reminder, whose text is a spell name."""
        with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
            self.collect(alerts=ALERTS + '''
local reminder = {text = GetSpellName(1)}
local function ShowSpell(alert)
    if fresh then
        local reminder = CopyTable(alert)
        reminder.text = "Soak"
    end
    reminder.TTS = enabled ~= false
end
''')

    def test_an_unrelated_local_of_the_same_name_does_not_matter(self):
        elsewhere = '''
    local function Describe(name)
        local text = string.format("%s!", name)
        return text
    end
'''
        spoken, _ = self.collect(alerts=ALERTS + elsewhere + BOOLEAN_TTS.replace(
            "self:PlayReminderSound({TTS = text})", ""))
        self.assertEqual(1, spoken["Right"])

    def test_a_comment_inside_a_long_string_is_text(self):
        spoken, _ = self.collect(alerts=ALERTS + '''
            local data = {internalID = "Code", text = "", TTS = false, func = [[return x -- boss2 only]]}
            self:AddEncounterAlert(data)
            self:AddEncounterAlert({internalID = "Next", text = "Next Call", TTS = true})
        ''')
        self.assertEqual(1, spoken["Next Call"])

    def test_a_block_comment_is_not_code(self):
        spoken, _ = self.collect(alerts=ALERTS + '''
            --[[
            self:AddEncounterAlert({internalID = "Old", text = "Retired Call", TTS = true})
            ]]
        ''')
        self.assertNotIn("Retired Call", spoken)

    def test_loc_without_an_enus_locale_refuses(self):
        with tempfile.TemporaryDirectory() as directory:
            root = write_source(directory, alerts=ALERTS + BOOLEAN_TTS.replace(
                "self:PlayReminderSound({TTS = text})", ""))
            (root / "NorthernSkyRaidTools" / "Locales" / "enUS.lua").unlink()
            with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
                checker.collect_spoken(root)

    def test_the_add_encounter_alert_definition_is_not_a_call(self):
        spoken, _ = self.collect(alerts=ALERTS + "\nfunction NSI:AddEncounterAlert(alertData)\nend\n")
        self.assertEqual(1, spoken["Taunt"])

    def test_a_nested_local_does_not_answer_for_the_text(self):
        """The write reads the outer text; a local in a closed block is not it."""
        for outer in ("local text = GetSpellName(1)\n", "local function Outer(spellName)\n    local text = spellName\n"):
            alerts = outer + '''
local function Show(alert)
    if alert.quiet then
        local text = "Quiet"
    end
    local reminder = CopyTable(alert)
    reminder.text = text
    reminder.TTS = not quiet
end
'''
            with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
                self.collect(alerts=ALERTS + alerts)

    def test_the_text_local_needs_one_readable_binding_ahead_of_the_write(self):
        binding = '        local text = self:Loc(isRight and "Right" or "Left")\n'
        write = "        reminder.text = text\n"
        self.assertIn(binding, BOOLEAN_TTS)
        for alerts in (
                BOOLEAN_TTS.replace(binding, "").replace(write, write + binding),
                BOOLEAN_TTS.replace(binding, binding + '        local text = "Other"\n'),
                BOOLEAN_TTS.replace(binding, binding + '        if late then text = "Late" end\n')):
            with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
                self.collect(alerts=ALERTS + alerts.replace("self:PlayReminderSound({TTS = text})", ""))

    def test_a_dash_pair_in_a_single_quoted_string_is_not_a_comment(self):
        stripped = checker.strip_lua_comments("local sep = '--' NSAPI:TTS(\"Kept\")\n")
        self.assertIn('NSAPI:TTS("Kept")', stripped)

    def test_a_block_comment_keeps_its_line_breaks(self):
        text = "a = 1\n--[[ one\ntwo\n]] b = 2\nc = 3\n"
        stripped = checker.strip_lua_comments(text)
        self.assertEqual(text.count("\n"), stripped.count("\n"))
        self.assertEqual("c = 3", stripped.splitlines()[4])

    def test_a_trailing_operator_continues_the_statement(self):
        with self.assertRaisesRegex(checker.UpstreamShapeError, "more than one line"):
            self.collect(alerts=ALERTS + "\n    reminder.TTS = alert.DirectionTTS ~= false and\n        alert.CustomCall\n")

    def test_loc_speaks_the_enus_entry(self):
        """NSI:Loc("TOPLEFT") is "Top Left" on enUS; only NSRT's own localisers are read."""
        spoken, _ = self.collect(direct=DIRECT_CALLS + 'self:PlayReminderSound({TTS = self:Loc("TOPLEFT")})\n')
        self.assertEqual(1, spoken["Top Left"])
        self.assertNotIn("TOPLEFT", spoken)
        for call in ('GetCallout("X")', 'Items.EquippedForEquipLoc("INVTYPE_HEAD")'):
            with self.assertRaisesRegex(checker.UpstreamShapeError, "PlayReminderSound"):
                self.collect(direct=DIRECT_CALLS + f"self:PlayReminderSound({{TTS = {call}}})\n")

    def test_every_reminder_sound_spelling_is_read(self):
        for call in ('self:PlayReminderSound{TTS = "Spaced"}', 'self:PlayReminderSound ({TTS = "Spaced"})'):
            spoken, _ = self.collect(direct=DIRECT_CALLS + call + "\n")
            self.assertEqual(1, spoken["Spaced"])

    def test_a_reminder_sound_default_does_not_hide_the_table(self):
        """A falsy default leaves PlayReminderSound speaking the table's TTS."""
        spoken, _ = self.collect(
            direct=DIRECT_CALLS + 'self:PlayReminderSound({TTS = "Table Call"}, loud and "Loud Call")\n')
        self.assertEqual(1, spoken["Table Call"])
        self.assertEqual(1, spoken["Loud Call"])

    def test_an_alert_table_is_read_whatever_its_internal_id(self):
        spoken, _ = self.collect(alerts=ALERTS + '''
            for _, id in ipairs({"A", "B"}) do
                self:AddEncounterAlert({internalID = id, text = "Orb Soak", TTS = true})
            end
        ''')
        self.assertEqual(1, spoken["Orb Soak"])
        with self.assertRaisesRegex(checker.UpstreamShapeError, "did not read"):
            self.collect(alerts=ALERTS + "\n    self:AddEncounterAlert(alertData)\n")

    def test_a_long_string_bracket_inside_a_quote_opens_nothing(self):
        spoken, _ = self.collect(alerts=ALERTS + '''
            local open = "[["
            self:AddEncounterAlert({internalID = "Hidden", text = "Hidden Inline", TTS = true})
            local close = "]]"
        ''')
        self.assertEqual(1, spoken["Hidden Inline"])

    def test_a_long_string_over_several_lines_is_not_code(self):
        long_string = BOOLEAN_TTS.replace(
            "local function ShowDirection(alert, isRight, speakAfter)",
            "local s = [[\n    print('he said \"hi')\n    ]]\n    local function ShowDirection(alert, text, speakAfter)").replace(
            "self:PlayReminderSound({TTS = text})", "")
        with self.assertRaisesRegex(checker.UpstreamShapeError, "own text"):
            self.collect(alerts=ALERTS + long_string)

    def test_a_reminder_sound_default_is_spoken(self):
        """PlayReminderSound(info, default) plays and speaks the default instead of the table."""
        spoken, _ = self.collect(direct=DIRECT_CALLS + 'self:PlayReminderSound(info, "Spread Out")\n')
        self.assertEqual(1, spoken["Spread Out"])
        with self.assertRaisesRegex(checker.UpstreamShapeError, "PlayReminderSound"):
            self.collect(direct=DIRECT_CALLS + "self:PlayReminderSound(info, spellName)\n")

    def test_a_helper_passing_an_alert_table_on_is_read(self):
        """Gemellus Prime hands its tables to a local helper that registers them."""
        spoken, _ = self.collect(alerts=ALERTS + '''
            AddTimelineAlert(self, {
                group = "G", internalID = "Pulse"..pulse.suffix, name = "Pulse (Inner)",
                text = "Push in: %p", TTS = self:EncounterAlertLoc("Pushback"), dur = 2,
            })
        ''')
        self.assertEqual(1, spoken["Pushback"])

    def test_a_one_off_reminder_is_not_an_alert(self):
        alerts = ALERTS + '''
            local info = self:CreateReminder({
                internalID = "WrongTarget", text = "Never Offered", TTS = false,
            })
        '''
        self.assertNotIn("Never Offered", checker.optional_texts(alerts))

    def test_an_inline_alert_is_read_only_to_its_closing_brace(self):
        with self.assertRaisesRegex(checker.UpstreamShapeError, "declares no TTS field"):
            self.collect(alerts=ALERTS + '''
                self:AddEncounterAlert({internalID = "Bare", text = "Bare"})
                local other = {TTS = "Elsewhere"}
                self:AddEncounterAlert({internalID = "Next", text = "Next", TTS = false})
            ''')

    def test_an_alert_speaking_a_placeholder_text_refuses(self):
        with self.assertRaisesRegex(checker.UpstreamShapeError, "placeholder"):
            self.collect(alerts=ALERTS + '\n    self:AddEncounterAlert({internalID = "P", text = "Push in: %p", TTS = true})\n')

    def test_a_reminder_sound_table_refuses_a_tts_it_cannot_read(self):
        with self.assertRaisesRegex(checker.UpstreamShapeError, "PlayReminderSound"):
            self.collect(direct=DIRECT_CALLS + "self:PlayReminderSound({TTS = unknown})\n")



FULL_VOCABULARY = (
    "Taunt\nBreath\nStack\nSoulstone\nSoak\nDon't soak\n"
    "Drop-Pool\nStack Up\nDisplayed Only\nSoak {rt1}\n")


class ShippedFileTests(unittest.TestCase):
    PKGMETA = """package-as: NorthernSkyRaidTools

ignore:
    - LICENSE # not Lua
    - "tools"
    - docs/*.lua

move-folders:
    NorthernSkyRaidTools/NorthernSkyRaidTools: NorthernSkyRaidTools
"""

    def shipped(self, pkgmeta, *names):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            if pkgmeta is not None:
                (root / ".pkgmeta").write_text(pkgmeta, encoding="utf-8")
            for name in names:
                (root / name).parent.mkdir(parents=True, exist_ok=True)
                (root / name).write_text("", encoding="utf-8")
            return [path.relative_to(root).as_posix() for path in checker.shipped_lua_files(root)]

    def test_files_the_packager_ignores_are_not_read(self):
        self.assertEqual(
            ["NorthernSkyRaidTools/tools/A.lua", "NorthernSkyRaidTools/tools.lua", "toolset/B.lua"],
            self.shipped(
                self.PKGMETA, "tools/sim/tests.lua", "docs/example.lua", "toolset/B.lua",
                "NorthernSkyRaidTools/tools.lua", "NorthernSkyRaidTools/tools/A.lua",
                "NorthernSkyRaidTools/Libs/C.lua"))

    def test_only_the_ignore_list_is_read(self):
        self.assertEqual(["tools/A.lua"], self.shipped(
            "ignore:\n- LICENSE\nmanual-changelog:\n- tools\n", "tools/A.lua"))

    def test_everything_is_read_without_a_pkgmeta(self):
        self.assertEqual(["tools/A.lua"], self.shipped(None, "tools/A.lua"))

    def test_an_ignored_test_suite_speaks_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            root = write_source(directory)
            (root / ".pkgmeta").write_text(self.PKGMETA, encoding="utf-8")
            expected = checker.collect_spoken(root)[0]
            tests = root / "tools" / "sim" / "tests.lua"
            tests.parent.mkdir(parents=True)
            tests.write_text(
                'n:PlayReminderSound({TTS=s:secret()})\nenv.NSAPI:TTS("Silent")\n', encoding="utf-8")
            self.assertEqual(expected, checker.collect_spoken(root)[0])


class OptionalTextTests(unittest.TestCase):
    """NSRT's editor saves TTS = true for a ticked box with no TTS text, which speaks the text."""

    def optional(self, alerts):
        return checker.optional_texts(alerts)

    def test_an_opt_in_or_overridden_alert_offers_its_text(self):
        optional = self.optional(ALERTS)
        for text in ("Drop-Pool", "Stack Up", "Displayed Only", "Taunt", "Breath"):
            self.assertIn(text, optional)

    def test_a_version_entry_is_offered_but_is_not_the_alert_text(self):
        alerts = ('local data = {Version = {versionNumber = 1, [1] = {text = "Orbs"}}, '
                  'internalID = "OrbSpawn", text = "Bait Orbs", TTS = true}\n'
                  'self:AddEncounterAlert(data)\n')
        self.assertEqual({"Bait Orbs": 1, "Orbs": 1}, dict(self.optional(alerts)))
        spoken, _ = checker.spoken_in_alerts(alerts, "Boss.lua")
        self.assertEqual({"Bait Orbs": 1}, dict(spoken))

    def test_a_special_display_offers_its_text_but_a_locked_alert_does_not(self):
        """The editor locks sound only for NoEdit; Vixilath's special display reminds from the alert."""
        alerts = ('local data = {internalID = "A", text = "Wrong Target", TTS = false, '
                  'isSpecialDisplay = true}\nself:AddEncounterAlert(data)\n'
                  'local data = {internalID = "B", text = "Auto Release", TTS = false, '
                  'NoEdit = true}\nself:AddEncounterAlert(data)\n')
        self.assertEqual({"Wrong Target": 1}, dict(self.optional(alerts)))

    def test_a_display_placeholder_is_not_offered(self):
        alerts = 'Add(self, {internalID = "Pulse", text = "Push in: %p", TTS = "Pushback"})\n'
        self.assertEqual({}, dict(self.optional(alerts)))

    def test_an_inline_alert_offers_its_text(self):
        optional = self.optional(INLINE_ALERTS)
        self.assertEqual(
            {"Inline Text": 1, "Bait End": 1, "Transition Puzzle": 1, "Oracle Left": 1}, dict(optional))

    def test_a_concatenated_text_is_not_offered_as_its_prefix(self):
        alerts = ('local data = {internalID = "Soak", text = "Soak {rt"..i.."}", '
                  'TTS = "Soak"}\nself:AddEncounterAlert(data)\n')
        self.assertEqual({}, dict(self.optional(alerts)))

    def test_an_uncovered_optional_text_fails_main(self):
        with tempfile.TemporaryDirectory() as directory:
            root = write_source(directory)
            vocabulary = root / "vocabulary.txt"
            vocabulary.write_text(FULL_VOCABULARY.replace("Stack Up\n", ""), encoding="utf-8")
            output = root / "uncovered.txt"
            self.assertEqual(1, checker.main(
                ["--source", str(root), "--vocabulary", str(vocabulary),
                 "--output", str(output)]))
            self.assertEqual("Stack Up\n", output.read_text(encoding="utf-8"))


class OptionalOutputTests(unittest.TestCase):
    def test_a_text_both_spoken_and_optional_is_written_once(self):
        alerts = ALERTS + ('\n    local data = {internalID = "Again", text = "Taunt", TTS = false}\n'
                           '    self:AddEncounterAlert(data)\n'
                           '    local data = {internalID = "Thrice", text = "Taunt", TTS = false}\n'
                           '    self:AddEncounterAlert(data)\n')
        with tempfile.TemporaryDirectory() as directory:
            root = write_source(directory, alerts=alerts)
            vocabulary = root / "vocabulary.txt"
            vocabulary.write_text("Stack\n", encoding="utf-8")
            output = root / "uncovered.txt"
            checker.main(["--source", str(root), "--vocabulary", str(vocabulary),
                          "--output", str(output), "--exit-zero"])
            lines = output.read_text(encoding="utf-8").splitlines()
            self.assertEqual(1, lines.count("Taunt"))
            self.assertEqual(len(lines), len(set(lines)))


class MainTests(unittest.TestCase):
    def run_main(self, vocabulary, *extra):
        with tempfile.TemporaryDirectory() as directory:
            root = write_source(directory)
            vocabulary_path = root / "vocabulary.txt"
            vocabulary_path.write_text(vocabulary, encoding="utf-8")
            return checker.main(
                ["--source", str(root), "--vocabulary", str(vocabulary_path), *extra])

    def test_uncovered_strings_fail(self):
        self.assertEqual(1, self.run_main("# comment\nStack\n"))

    def test_full_coverage_passes(self):
        self.assertEqual(0, self.run_main(
            FULL_VOCABULARY))

    def test_exit_zero_reports_without_failing(self):
        self.assertEqual(0, self.run_main("Stack\n", "--exit-zero"))

    def test_an_empty_vocabulary_is_an_error(self):
        self.assertEqual(2, self.run_main("# only a comment\n"))


DIRECT_CALLS_WITH_BUFFS = DIRECT_CALLS + '''
local buffs = {
    [1] = 6673, -- Battle Shout
    [13] = {381741, 381757},
}
'''


class ComposedSnapshotTests(unittest.TestCase):
    def run_main(self, direct, *extra):
        with tempfile.TemporaryDirectory() as directory:
            root = write_source(directory, direct=direct)
            vocabulary_path = root / "vocabulary.txt"
            vocabulary_path.write_text(
                FULL_VOCABULARY, encoding="utf-8")
            snapshot_path = root / "composed.txt"
            return checker.main(
                ["--source", str(root), "--vocabulary", str(vocabulary_path),
                 *(argument.replace("SNAPSHOT", str(snapshot_path)) for argument in extra)])

    def test_a_written_snapshot_round_trips(self):
        self.assertEqual(0, self.run_main(
            DIRECT_CALLS_WITH_BUFFS,
            "--write-composed", "SNAPSHOT", "--composed", "SNAPSHOT"))

    def test_a_new_composed_site_fails_the_check(self):
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "composed.txt"
            self.assertEqual(0, self.run_main(
                DIRECT_CALLS_WITH_BUFFS, "--write-composed", str(snapshot)))
            self.assertEqual(1, self.run_main(
                DIRECT_CALLS_WITH_BUFFS + '\nNSAPI:TTS("Stack "..count)\n',
                "--composed", str(snapshot)))

    def test_a_changed_buff_table_fails_the_check(self):
        """The Rebuff site speaks buff names, so a new class buff is a new string."""
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "composed.txt"
            self.assertEqual(0, self.run_main(
                DIRECT_CALLS_WITH_BUFFS, "--write-composed", str(snapshot)))
            self.assertEqual(1, self.run_main(
                DIRECT_CALLS_WITH_BUFFS.replace("[1] = 6673,", "[1] = 6673,\n    [7] = 462854,"),
                "--composed", str(snapshot)))

    def test_every_buff_table_in_a_file_is_read(self):
        """Only reading the first table would pass the snapshot while a second one drifts."""
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "composed.txt"
            doubled = DIRECT_CALLS_WITH_BUFFS + "\nlocal buffs = {\n    [2] = 17,\n}\n"
            self.assertEqual(0, self.run_main(doubled, "--write-composed", str(snapshot)))
            self.assertIn("17", snapshot.read_text(encoding="utf-8"))

    def test_a_rebuff_site_with_no_buff_table_refuses_to_snapshot(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(2, self.run_main(
                DIRECT_CALLS, "--write-composed", str(Path(directory) / "composed.txt")))

    def test_the_exit_zero_report_still_fails_on_snapshot_drift(self):
        """--exit-zero forgives uncovered strings, not an unenumerated composed site."""
        with tempfile.TemporaryDirectory() as directory:
            snapshot = Path(directory) / "composed.txt"
            self.assertEqual(0, self.run_main(
                DIRECT_CALLS_WITH_BUFFS, "--write-composed", str(snapshot)))
            self.assertEqual(1, self.run_main(
                DIRECT_CALLS_WITH_BUFFS + '\nNSAPI:TTS("Stack "..count)\n',
                "--composed", str(snapshot), "--exit-zero"))


class TrackedVocabularyTests(unittest.TestCase):
    """Each string lives in exactly one vocabulary, so overlap means one went stale."""

    def read(self, name):
        return checker.load_vocabulary([REPOSITORY_ROOT / name])

    def test_no_string_lives_in_two_vocabularies(self):
        names = ["nsrt-vocabulary.txt", "nsrt-alert-vocabulary.txt",
                 "nsrt-extra-vocabulary.txt"]
        for first in names:
            for second in names:
                if first < second:
                    self.assertEqual(set(), self.read(first) & self.read(second),
                                     f"{first} overlaps {second}")

    def test_the_supplement_is_not_empty(self):
        self.assertTrue(self.read("nsrt-extra-vocabulary.txt"))


if __name__ == "__main__":
    unittest.main()
