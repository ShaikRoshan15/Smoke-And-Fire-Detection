import unittest

from app import create_app
from config import Config


class StaticAssetCacheTests(unittest.TestCase):
    def test_conditional_static_request_returns_200(self):
        original_database_uri = Config.SQLALCHEMY_DATABASE_URI
        Config.SQLALCHEMY_DATABASE_URI = "sqlite://"
        try:
            app = create_app(predictor=object())
        finally:
            Config.SQLALCHEMY_DATABASE_URI = original_database_uri

        with app.test_client() as client:
            first_response = client.get("/static/favicon.svg")
            second_response = client.get(
                "/static/favicon.svg",
                headers={
                    "If-None-Match": first_response.headers["ETag"],
                    "If-Modified-Since": first_response.headers["Last-Modified"],
                },
            )
            self.assertEqual(second_response.status_code, 200)
            self.assertEqual(second_response.data, first_response.data)
            first_response.close()
            second_response.close()


if __name__ == "__main__":
    unittest.main()
