# Road quizzes

Daily trivia games inspired by [Boreen](https://boreen.ie), and not connected to it. Seven typed-answer questions, 25 seconds each. Rarer answers go further along the road.

| Game | Place | Road | Files |
| --- | --- | --- | --- |
| Bayr | Isle of Man | TT course, 37.73 miles | `bayr.html`, `bayr-questions.js` |
| Loanen | County Antrim | Causeway Coastal Route, Belfast to Portrush, about 88 miles | `antrim.html`, `antrim-questions.js` |
| Bownder | Cornwall | A30, Launceston to Land's End, about 78 miles | `cornwall.html`, `cornwall-questions.js` |

- `game.js` and `style.css` are shared. Each page sets an `EDITION` object with its map, road and wording. There is no build step or server.
- Everyone gets the same round each day. Questions are reshuffled once the bank has been used.
- Changing the number of questions changes the daily rounds, including past ones.
- Answers sit in five groups from commonest to rarest. The groups are estimates, not player data.
- Streaks and progress are kept in the browser's `localStorage`, separately for each game.
