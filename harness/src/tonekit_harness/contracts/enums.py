"""Speaker vocabulary shared by the session bundle and the corpus registry (contracts.md
sections 2 and 3). Enum values only, never free text: no names, emails or contact details."""

from __future__ import annotations

from typing import Literal

Background = Literal["native", "heritage", "learner", "prefer_not"]
# Mandarin's places, then Yoruba's (R141); "other" and "prefer_not" are both's. The server checks a
# bundle's answers against its deck's lect (site/src/upload/bundle.ts).
GrewUpHearing = Literal[
    "mainland", "taiwan", "singapore_malaysia", "hong_kong_macau", "other", "prefer_not", "nigeria", "benin_togo"
]
# which characters the speaker reads (R74); Yoruba cards are tone-marked Latin script (R141)
Script = Literal["simplified", "traditional", "latin"]
# how the cards were shown: Mandarin characters with or without pinyin; Yoruba always tone-marked (R141)
Reading = Literal["hanzi", "hanzi+pinyin", "tone_marks"]
