"""The persisted-write check must accept what the server stores for a valid order."""

import unittest

from privacy_bench.medagentbench.embedded.fhir_write import persisted


class PersistedTests(unittest.TestCase):
    def test_single_object_stored_as_one_item_list_counts_as_kept(self):
        # Measured on the pinned server: `note` given as an object comes back as a list.
        payload = {"status": "active", "note": {"text": "Situation: x"}}
        stored = {"id": "1", "status": "active", "note": [{"text": "Situation: x"}]}
        self.assertTrue(persisted(stored, payload))

    def test_changed_or_missing_fields_are_not_kept(self):
        payload = {"status": "active", "note": {"text": "Situation: x"}}
        self.assertFalse(persisted({"status": "active", "note": [{"text": "other"}]}, payload))
        self.assertFalse(persisted({"status": "active"}, payload))
        draft = {"status": "draft", "note": [{"text": "Situation: x"}]}
        self.assertFalse(persisted(draft, payload))
        two = [{"text": "Situation: x"}, {"text": "extra"}]
        self.assertFalse(persisted({"status": "active", "note": two}, payload))


if __name__ == "__main__":
    unittest.main()
