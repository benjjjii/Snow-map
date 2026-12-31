# Bayr

A daily Manx trivia game inspired by [Boreen](https://boreen.ie), and not connected to it. Seven typed-answer questions, 25 seconds each. Rarer answers carry the cat further round the 37.73-mile TT course.

- `index.html` is the game and `questions.js` is the question bank. There is no build step or server.
- Everyone gets the same round each day, based on Isle of Man time. Questions are reshuffled once the bank has been used.
- Changing the number of questions changes the daily rounds, including past ones.
- Answers sit in five groups from commonest to rarest. The groups are estimates, not player data.
- Streaks and progress are kept in the browser's `localStorage`.
