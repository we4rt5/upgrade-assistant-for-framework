import unittest

from compatibility import (
    MODEL_QUESTION,
    PART_QUESTION,
    PROCESSOR_QUESTIONS,
    configuration_question,
    question_with_clarification,
)


class CompatibilityTest(unittest.TestCase):
    def test_purchase_requires_confirmed_processor(self):
        for question in (
            "Which RAM should I buy for my 13 Pro?",
            "I might have Ryzen AI 300. What RAM should I order for my 13 Pro?",
            "Should I buy a PCIe Gen 4 or Gen 5 SSD for my Framework 13 Pro?",
        ):
            with self.subTest(question=question):
                self.assertEqual(configuration_question(question), PROCESSOR_QUESTIONS["laptop-13-pro"])

    def test_unspecified_device_or_pro_part_prompts_for_detail(self):
        self.assertEqual(configuration_question("Which SSD should I order?"), MODEL_QUESTION)
        self.assertEqual(configuration_question("Will that Pro component fit in my Framework Laptop 13?"), PART_QUESTION)

    def test_documented_configuration_and_general_questions_pass_through(self):
        for question in (
            "What RAM should I buy for my 13 Pro with AMD Ryzen AI 300?",
            "What kit adds a Pro touchpad to my regular Framework 13?",
            "Which step unplugs the webcam cable in the Framework Laptop 13 Webcam Replacement Guide?",
            "Where should I look for BIOS and Windows drivers after changing my Framework Laptop 13 mainboard?",
            "Do the Intel 13th Gen and Intel Core Series 3 versions of Laptop 12 share one BIOS download?",
            "Is there a separate Framework BIOS download for the Intel and AMD Laptop 13 Pro variants?",
            "Will RAM rated above the supported speed run at its full rating in a Framework Laptop 12?",
            "What's the estimate for swapping the memory module in a Laptop 12?",
            "Will the Intel Core Ultra Series 3 Pro mainboard fit an earlier Laptop 13, and can it use my old SO-DIMM RAM?",
        ):
            with self.subTest(question=question):
                self.assertIsNone(configuration_question(question))

    def test_processor_follow_up_carries_original_task(self):
        original = "I might have Ryzen AI 300. Which memory fits my Framework Laptop 13 Pro?"
        history = [
            {"role": "user", "content": original},
            {"role": "assistant", "content": configuration_question(original)},
        ]
        clarified = question_with_clarification("My processor is Intel Core Ultra Series 3", history)
        self.assertIn(original, clarified)
        self.assertIsNone(configuration_question(clarified))
        new_question = "What does the Framework Laptop 12 hinge job take?"
        self.assertEqual(question_with_clarification(new_question, history), new_question)
