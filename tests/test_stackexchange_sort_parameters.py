import unittest
import urllib.parse
from unittest.mock import patch

from sources.web import stackoverflow_common_errors


class StackExchangeSearchSortTests(unittest.TestCase):
    def test_common_error_search_uses_supported_votes_sort(self):
        with patch("sources.web._stackexchange_get", return_value=[]) as get_items:
            self.assertEqual(stackoverflow_common_errors(limit=3), [])

        requested_url = get_items.call_args.args[0]
        params = urllib.parse.parse_qs(urllib.parse.urlparse(requested_url).query)
        self.assertEqual(params["sort"], ["votes"])
        self.assertEqual(params["order"], ["desc"])
        self.assertEqual(params["site"], ["stackoverflow"])
        self.assertEqual(params["min"], ["10"])
        self.assertEqual(params["pagesize"], ["3"])


if __name__ == "__main__":
    unittest.main()
