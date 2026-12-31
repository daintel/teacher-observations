import unittest
import sys
from pathlib import Path

from pydantic import ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from main import normalize_changes, prepare_draft_update
from observation_models import ObservationCreate, ObservationUpdate, normalize_observation_choices


class ChoiceNormalizationTests(unittest.TestCase):
    def test_update_drops_empty_items_and_keeps_selected_items(self):
        payload = ObservationUpdate.model_validate({
            "activities": ["", "research"],
            "practiceElements": ["", "prof_tools"],
        })
        self.assertEqual(payload.activities, ["research"])
        self.assertEqual(payload.practiceElements, ["prof_tools"])

    def test_create_and_update_accept_empty_or_mixed_choice_arrays(self):
        self.assertEqual(ObservationUpdate.model_validate({"activities": [""]}).activities, [])
        mixed = ObservationCreate.model_validate({
            "observerId": "0123456789abcdef01234567",
            "observedTeacherId": "1123456789abcdef01234567",
            "academicPeriodId": "2123456789abcdef01234567",
            "templateId": "3123456789abcdef01234567",
            "activities": ["", "research", "   ", "pair"],
            "practiceElements": ["prof_tools", ""],
        })
        self.assertEqual(mixed.activities, ["research", "pair"])
        self.assertEqual(mixed.practiceElements, ["prof_tools"])

    def test_unknown_nonempty_codes_still_fail_validation(self):
        with self.assertRaises(ValidationError):
            ObservationUpdate.model_validate({"activities": ["", "not-a-choice"]})

    def test_autosave_persists_cleanup_and_reopen_keeps_selected_values(self):
        old_draft = {
            "activities": ["", "research"],
            "practiceElements": ["", "prof_tools"],
            "lessonTopic": "Topic before autosave",
        }
        changes = normalize_changes({"lessonTopic": "Topic after autosave"})
        updated, fields_to_write = prepare_draft_update(old_draft, changes)

        self.assertEqual(updated["lessonTopic"], "Topic after autosave")
        self.assertTrue({"activities", "practiceElements"}.issubset(fields_to_write))
        persisted = {**old_draft, **{field: updated[field] for field in fields_to_write}}
        reopened = normalize_observation_choices(persisted)
        self.assertEqual(reopened["activities"], ["research"])
        self.assertEqual(reopened["practiceElements"], ["prof_tools"])

    def test_autosave_without_other_edits_still_cleans_old_draft(self):
        old_draft = {"activities": ["", "research"], "practiceElements": [" ", "prof_tools"]}
        updated, fields_to_write = prepare_draft_update(old_draft, {})
        self.assertEqual(fields_to_write, {"activities", "practiceElements"})
        self.assertEqual(updated["activities"], ["research"])
        self.assertEqual(updated["practiceElements"], ["prof_tools"])


if __name__ == "__main__":
    unittest.main()
