import json

from plugandcrawl import DefaultPage, Scraper, PageResult

input = {
    "id": 1,
    "url": "https://www.amazon.com/Amazon-nightstands-offices-kitchens-Designed/dp/B0HM2KR5HN/"
}

pipelines=[
    "docs/examples/amazon_product/template_details.yaml",
    "docs/examples/amazon_product/template_similar.yaml"
]

class AmazonPage(DefaultPage):
    async def solve_amazon_captcha(self):
        """Custom method required for solving Amazon captcha"""
        # Might be using for example 'amazoncaptcha' python library
        print("Solving amazon captcha...")

def save_to_separate_jsons(result: PageResult):
    with open("test.json", "w", encoding="utf-8") as file:
        file.write(json.dumps(result.to_dict()))

amazon_scraper = Scraper(
    page_class=AmazonPage,
    pipelines=pipelines,
    on_save=save_to_separate_jsons
)

if __name__ == "__main__":
    output = amazon_scraper.run_sync(input)
