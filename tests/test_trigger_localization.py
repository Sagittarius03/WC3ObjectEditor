from unittest import TestCase
from unittest.mock import patch

from core.jass_cleanup import analyse
from core.jass_diagnostics import check_source
from core.trigger_blocks import Argument, Block, Catalogue, GROUPS
from utils.i18n import tr


DATA = b"""
[TriggerCategories]
TC_UNIT=WESTRING_TRIGCAT_UNIT
[TriggerTypes]
integer=0,1,1,WESTRING_INT
[TriggerParams]
OperatorEqual=0,ComparisonOperator,"==",WESTRING_EQUAL
Player00=0,player,Player(0),WESTRING_PLAYER
[TriggerConditions]
OperatorCompareInteger=0,integer,ComparisonOperator,integer
[TriggerEvents]
MapInitializationEvent=0,nothing
[TriggerActions]
IfThenElseMultiple=1,nothing
CustomScriptCode=0,scriptcode
"""
LABELS = b'MapInitializationEvent="Map Initialization"\nCustomScriptCode="Custom script"'
WORDS = "WESTRING_INT=Целое число\nWESTRING_EQUAL=равно\nWESTRING_PLAYER=Игрок 1"


class TriggerLocaleTests(TestCase):
    def test_mixed_language_installation(self):
        for locale, event, kind, op, category, header, branch in (
                ("ru", "Инициализация карты", "Целое число", "равно", "Юнит", "События", "Если · условия"),
                ("en", "Map initialization", "Integer", "equal to", "Unit", "Events", "If · Conditions")):
            with self.subTest(locale=locale), patch("utils.i18n.language", return_value=locale):
                cat = Catalogue(DATA, LABELS, WORDS.encode())
                self.assertEqual(cat.title("MapInitializationEvent"), event)
                self.assertEqual(cat.types["integer"][1], kind)
                self.assertIn(kind, cat.title("OperatorCompareInteger"))
                self.assertEqual(cat.categories["TC_UNIT"], category)
                self.assertEqual(cat.params["OperatorEqual"], ("ComparisonOperator", "==", op))
                self.assertEqual(tr(GROUPS[0]), header)
                self.assertEqual(cat.new(2, "IfThenElseMultiple").branches()[0][1], branch)
                self.assertEqual(cat.params["Player00"][2], "Player 1" if locale == "en" else "Игрок 1")

    def test_code_and_map_text_are_unchanged(self):
        from ui.trigger_blocks import block_text
        node = Block(2, "CustomScriptCode", [Argument(3, 'call BJDebugMsg("Привет, world!")')])
        packed = node.pack()
        for locale in ("ru", "en"):
            with patch("utils.i18n.language", return_value=locale):
                cat = Catalogue(DATA, LABELS, WORDS.encode())
                self.assertIn(node.arguments[0].value, block_text(cat, node))
                self.assertEqual(cat.literal(node.arguments[0].value, "scriptcode"), node.arguments[0].value)
                self.assertEqual(node.pack(), packed)

    def test_diagnostics_and_cleanup_use_the_selected_language(self):
        source = "function Test takes nothing returns nothing\nlocal group g = CreateGroup()\nendfunction\n"
        for locale, syntax, warning in (("en", "Expected", "Temporary resource"),
                                        ("ru", "Ожидается", "Временный ресурс")):
            with patch("utils.i18n.language", return_value=locale):
                self.assertIn(syntax, check_source("if true\n", "jass")[0][1])
                report = analyse(source, "report")
                self.assertIn(warning, report.warnings[0][1])
                self.assertIn("DestroyGroup", report.warnings[0][1])
                self.assertEqual(report.code, source)

