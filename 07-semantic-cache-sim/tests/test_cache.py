import unittest

from semantic_cache_sim import SemanticCache, similarity


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class SemanticCacheTests(unittest.TestCase):
    def test_similarity_and_semantic_hit(self):
        self.assertEqual(similarity("", ""), 1.0)
        cache = SemanticCache[str](similarity_threshold=0.5)
        cache.put("How do I reset my password?", "reset-help")
        self.assertEqual(cache.get("How can I reset my password?"), "reset-help")
        self.assertEqual(cache.stats().hits, 1)

    def test_lru_eviction(self):
        cache = SemanticCache[str](max_entries=2, similarity_threshold=1.0)
        cache.put("one", "1")
        cache.put("two", "2")
        self.assertEqual(cache.get("one"), "1")
        cache.put("three", "3")
        self.assertIsNone(cache.get("two"))
        self.assertEqual(cache.stats().evictions, 1)

    def test_ttl_expiry_counts_as_miss(self):
        clock = Clock()
        cache = SemanticCache[str](ttl_seconds=5, clock=clock, similarity_threshold=1.0)
        cache.put("hello", "world")
        clock.now = 5
        self.assertIsNone(cache.get("hello"))
        self.assertEqual(cache.stats().misses, 1)

    def test_distinct_unicode_and_symbol_queries_do_not_collide(self):
        cache = SemanticCache[str]()
        cache.put("北京天气", "sunny")
        self.assertIsNone(cache.get("发票下载"))
        self.assertEqual(similarity("?", "!"), 0.0)
        self.assertEqual(similarity("🐕", "🐈"), 0.0)
        self.assertEqual(similarity("café", "CAFE\u0301"), 1.0)

    def test_exact_matches_win_even_when_features_tie(self):
        cache = SemanticCache[str]()
        cache.put("RESET?", "first")
        cache.put("reset", "second")
        self.assertEqual(cache.get(" reset "), "second")
        self.assertTrue(cache.invalidate("ＲＥＳＥＴ"))
        self.assertEqual(cache.get("reset?"), "first")

    def test_expiry_precedes_capacity_eviction(self):
        clock = Clock()
        cache = SemanticCache[str](max_entries=2, ttl_seconds=5, clock=clock)
        cache.put("old", "old")
        clock.now = 3
        cache.put("fresh", "fresh")
        cache.get("old")
        clock.now = 5
        cache.put("latest", "latest")
        self.assertEqual(cache.get("fresh"), "fresh")
        self.assertEqual(cache.stats().evictions, 1)

    def test_invalid_settings(self):
        for kwargs in ({"max_entries": 1.5}, {"ttl_seconds": float("nan")}, {"similarity_threshold": True}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                SemanticCache(**kwargs)


if __name__ == "__main__":
    unittest.main()
