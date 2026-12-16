import importlib.util
import json
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "update_data.py"
SPEC = importlib.util.spec_from_file_location("update_data", SCRIPT)
update_data = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(update_data)


class NextFlightMenuTests(unittest.TestCase):
    def test_scrapes_products_from_next_flight_payload(self):
        product = {
            "name": "Lemon Yacht Club Rosin Vape",
            "category": "vapes",
            "priceMin": 52.69,
            "priceMax": 52.69,
            "unit": ".5g",
            "sourceUrl": "/product/lemon-yacht-club",
        }
        flight = "3c:" + json.dumps({"products": [product]})
        html = "<script>self.__next_f.push(" + json.dumps([1, flight]) + ")</script>"
        update_data.ARGS = Namespace(debug=False)
        store = {
            "name": "Test Dispensary",
            "url": "https://mncannabishub.com/dispensaries/test/menu",
        }

        with patch.object(update_data, "fetch", return_value=html):
            items = update_data.scrape_hub(store)

        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["name"], product["name"])
        self.assertEqual(items[0]["price"], 52.69)
        self.assertEqual(items[0]["size"], "0.5g")
        self.assertEqual(items[0]["url"], "https://mncannabishub.com/product/lemon-yacht-club")


if __name__ == "__main__":
    unittest.main()
