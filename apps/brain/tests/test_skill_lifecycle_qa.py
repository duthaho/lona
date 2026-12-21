"""Regression cases found during DUTH-280 QA."""

from test_skills import SkillFixture


class SkillLifecycleQA(SkillFixture):
    def test_removed_manual_evidence_can_be_added_again(self):
        self.onboard()
        command = "evidence: https://example.com/post Retrieval"
        self.send(command)
        self.send("/b evidence rm " + self.confirmed()[0]["id"])
        self.assertEqual([], self.confirmed())

        self.send(command)

        self.assertEqual(1, len(self.confirmed()))
        self.assertEqual("https://example.com/post", self.confirmed()[0]["url"])
        self.assertIn("Retrieval: 1/5; evidence 1;", self.skills.view())

    def test_onboard_after_removing_all_starter_skills(self):
        self.onboard()
        for skill in self.skills.active():
            self.send("/b skill rm " + skill["id"])
        self.assertEqual([], self.skills.active())

        self.send("/b onboard")
        self.send("✅ " + self.code())

        self.assertEqual(8, len(self.skills.active()))
        self.llm.call.assert_not_called()
