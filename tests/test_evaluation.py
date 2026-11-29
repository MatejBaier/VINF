import unittest

from modules.evaluation import (RECALL_LEVELS, average, average_precision, eleven_point_precisions, evaluate, f_measure,
                                interpolated_precision, pool, precision_at, precision_recall_points, recall_at,
                                reciprocal_rank, set_measures, url_to_slug)

# expected values are the worked examples from the lecture "Hodnotenie úspešnosti" (travel agencies in Greece)





def ranking(size, relevant_ranks):
    # documents d1 ... d<size> in this order and the set of the relevant ones
    results = [f"d{rank}" for rank in range(1, size + 1)]
    relevant = {f"d{rank}" for rank in relevant_ranks}
    return results, relevant


# the two ranked results from the lecture: 20 results with 5 relevant and 15 results with 3 relevant
SYSTEM_1 = ranking(20, [1, 3, 6, 10, 20])
SYSTEM_2 = ranking(15, [1, 3, 15])





class TestEvaluationMetrics(unittest.TestCase):

    def test_metrics(self):
        results = ["fox", "arctic-fox", "wolf", "red-fox", "lynx"]
        relevant = {"arctic-fox", "red-fox", "fennec-fox"}
        self.assertAlmostEqual(precision_at(results, relevant, 5), 2 / 5)
        self.assertAlmostEqual(precision_at(results, relevant, 10), 2 / 10)       # missing results count as not relevant
        self.assertAlmostEqual(recall_at(results, relevant, 10), 2 / 3)
        self.assertAlmostEqual(reciprocal_rank(results, relevant), 1 / 2)
        self.assertEqual(reciprocal_rank(["wolf"], relevant), 0.0)

    def test_url_to_slug(self):
        self.assertEqual(url_to_slug("https://a-z-animals.com/animals/arctic-fox/"), "arctic-fox")
        self.assertEqual(url_to_slug("https://a-z-animals.com/animals/arctic-fox/pictures/"), "arctic-fox")
        self.assertEqual(url_to_slug("https://a-z-animals.com/blog/foxes/"), "https://a-z-animals.com/blog/foxes/")

    def test_f_measure(self):
        self.assertAlmostEqual(f_measure(0.4, 0.6), 2 * 0.4 * 0.6 / (0.4 + 0.6))
        self.assertAlmostEqual(f_measure(0.4, 0.6, beta=0), 0.4)                  # beta = 0 is the precision
        self.assertGreater(f_measure(0.4, 0.6, beta=2), f_measure(0.4, 0.6))      # beta > 1 prefers the (higher) recall
        self.assertLess(f_measure(0.4, 0.6, beta=0.5), f_measure(0.4, 0.6))
        self.assertEqual(f_measure(0.0, 0.0), 0.0)

    def test_evaluate(self):
        results = ["fox", "arctic-fox", "wolf", "red-fox", "lynx"]
        relevant = {"arctic-fox", "red-fox", "fennec-fox"}
        scores = evaluate(results, relevant, collection_size=100)
        self.assertAlmostEqual(scores["F1@10"], f_measure(scores["P@10"], scores["R@10"]))
        self.assertAlmostEqual(scores["AP"], (1 / 2 + 2 / 4) / 3)
        self.assertAlmostEqual(scores["P11"], average(scores["levels"]))
        self.assertEqual(scores["TP"] + scores["FP"] + scores["FN"] + scores["TN"], 100)
        self.assertNotIn("TP", evaluate(results, relevant))                     # without the collection size there is no confusion matrix





class TestLectureExamples(unittest.TestCase):

    def test_confusion_matrix(self):
        # 100 documents, 10 relevant, the system returned 15 documents, 6 of them relevant
        results = [f"r{number}" for number in range(6)] + [f"n{number}" for number in range(9)]
        relevant = {f"r{number}" for number in range(10)}
        self.assertAlmostEqual(precision_at(results, relevant, 15), 0.4)
        self.assertAlmostEqual(recall_at(results, relevant, 15), 0.6)

        measures = set_measures(results, relevant, 100)
        self.assertEqual((measures["TP"], measures["FP"], measures["FN"], measures["TN"]), (6, 9, 4, 81))
        self.assertAlmostEqual(measures["Specificity"], 0.9)
        self.assertAlmostEqual(measures["Fall-out"], 0.1)
        self.assertAlmostEqual(measures["Accuracy"], 0.87)
        self.assertAlmostEqual(measures["BACC"], 0.75)

    def test_no_results(self):
        # a system which returns nothing has a high accuracy and specificity, but the balanced accuracy is only 0.5
        relevant = {f"r{number}" for number in range(10)}
        measures = set_measures([], relevant, 100)
        self.assertAlmostEqual(measures["Accuracy"], 0.9)
        self.assertAlmostEqual(measures["Specificity"], 1.0)
        self.assertAlmostEqual(measures["Fall-out"], 0.0)
        self.assertAlmostEqual(measures["BACC"], 0.5)

    def test_precision_recall_points(self):
        results, relevant = SYSTEM_1
        points = precision_recall_points(results, relevant)
        expected = {1: (True, 1.00, 0.20), 2: (False, 0.50, 0.20), 3: (True, 0.67, 0.40), 6: (True, 0.50, 0.60),
                    7: (False, 0.43, 0.60), 10: (True, 0.40, 0.80), 19: (False, 0.21, 0.80), 20: (True, 0.25, 1.00)}
        for rank, (is_relevant, precision, recall) in expected.items():
            self.assertEqual(points[rank - 1][0], rank)
            self.assertEqual(points[rank - 1][1], is_relevant)
            self.assertAlmostEqual(points[rank - 1][2], precision, places=2)
            self.assertAlmostEqual(points[rank - 1][3], recall, places=2)

    def test_eleven_point_precisions(self):
        expected_1 = [1.00, 1.00, 1.00, 0.67, 0.67, 0.50, 0.50, 0.40, 0.40, 0.25, 0.25]
        expected_2 = [1.00, 1.00, 1.00, 1.00, 0.67, 0.67, 0.67, 0.20, 0.20, 0.20, 0.20]
        for (results, relevant), expected in ((SYSTEM_1, expected_1), (SYSTEM_2, expected_2)):
            levels = eleven_point_precisions(results, relevant)
            self.assertEqual(len(levels), len(RECALL_LEVELS))
            for value, expected_value in zip(levels, expected):
                self.assertAlmostEqual(value, expected_value, places=2)

    def test_eleven_point_average(self):
        # P11 = 1/11 * sum over the levels of the average over both queries = 0.61
        levels_1 = eleven_point_precisions(*SYSTEM_1)
        levels_2 = eleven_point_precisions(*SYSTEM_2)
        p11 = average([(value_1 + value_2) / 2 for value_1, value_2 in zip(levels_1, levels_2)])
        self.assertAlmostEqual(p11, 0.61, places=2)
        self.assertAlmostEqual(p11, average([average(levels_1), average(levels_2)]))      # the order of averaging does not matter

    def test_mean_average_precision(self):
        # MAP = (0.564 + 0.623) / 2 = 0.594 in the lecture, which rounds 2/3 to 0.67
        ap_1 = average_precision(*SYSTEM_1)
        ap_2 = average_precision(*SYSTEM_2)
        self.assertAlmostEqual(ap_1, (1 + 2 / 3 + 3 / 6 + 4 / 10 + 5 / 20) / 5)
        self.assertAlmostEqual(ap_2, (1 + 2 / 3 + 3 / 15) / 3)
        self.assertAlmostEqual(average([ap_1, ap_2]), 0.594, delta=0.002)

    def test_not_reached_recall(self):
        # recall levels which the system does not reach have precision 0, a system without relevant results has 0 everywhere
        results, relevant = ranking(10, [2])
        relevant = relevant | {"missing"}
        points = precision_recall_points(results, relevant)
        self.assertAlmostEqual(interpolated_precision(points, 0.0), 0.5)
        self.assertAlmostEqual(interpolated_precision(points, 0.5), 0.5)
        self.assertEqual(interpolated_precision(points, 0.6), 0.0)
        self.assertEqual(eleven_point_precisions(["x", "y"], {"z"}), [0.0] * 11)
        self.assertEqual(average_precision(["x", "y"], {"z"}), 0.0)

    def test_pool(self):
        rankings = [["a", "b", "c"], ["b", "d"], []]
        self.assertEqual(pool(rankings, 2), {"a", "b", "d"})
        self.assertEqual(pool(rankings, 10), {"a", "b", "c", "d"})
