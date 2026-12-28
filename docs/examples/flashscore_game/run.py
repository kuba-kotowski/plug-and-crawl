import json
from functools import partial

from plugandcrawl import DefaultParser, Scraper, PageResult

input = [
    "https://www.flashscore.com/match/football/bournemouth-OtpNdwrc/tottenham-UDg08Ohm/?mid=fP7eE3r1",
    "https://www.flashscore.com/match/football/aston-villa-W00wmLO0/leeds-tUxUbLR2/?mid=trVrmRq2"
]

pipelines = [
    "docs/examples/flashscore_game/game_details.yaml",
    "docs/examples/flashscore_game/game_events.yaml",
    "docs/examples/flashscore_game/game_stats.yaml"
]

class FlashscoreParser(DefaultParser):
    def class_to_side_name(self, value: str):
        if "homeParticipant" in value:
            return "home"
        elif "awayParticipant" in value:
            return "away"
        return value

def append_to_jsonl(result: PageResult, path: str):
    with open(path, "a", encoding="utf-8") as file:
        file.write(json.dumps(result.to_dict(), ensure_ascii=False) + "\n")

def on_error(error, name, result: PageResult):
    print(f"{result.url} [{name}]: {error}")

flashscore_scraper = Scraper(
    pipelines=pipelines, 
    parser_class=FlashscoreParser,
    on_save=partial(append_to_jsonl, path="master_test_output.jsonl"), 
    on_error=on_error
)

if __name__ == "__main__":
    flashscore_scraper.run_sync(input)
