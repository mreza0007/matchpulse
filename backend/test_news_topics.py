import unittest
from news_topics import classify_news

class NewsTopicTests(unittest.TestCase):
    def test_injury_and_suspension(self):
        self.assertEqual(classify_news("مصدومیت بازیکن رئال مادرید")["topic"], "injury")
        self.assertEqual(classify_news("Real Madrid player injured in training")["topic"], "injury")
        self.assertEqual(classify_news("محرومیت مدافع")["topic"], "suspension")

    def test_neutral_does_not_invent_medical_claim(self):
        self.assertIsNone(classify_news("Real Madrid wins 2-0")["topic"])
        self.assertEqual(classify_news("")["importance"], 0)

if __name__ == "__main__":
    unittest.main()
