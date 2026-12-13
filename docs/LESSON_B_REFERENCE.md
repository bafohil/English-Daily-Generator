# Урок 002: The Letter B

Краткая справка; канонический источник данных — `lessons/lesson_002_B.json` (структура та же, что у урока A).

- Буква: B b, название /biː/ («би»), целевой звук /b/.
- Слова: Bee /biː/ — пчела (bee), Banana /bəˈnɑːnə/ — банан (banana), Ball /bɔːl/ — мяч (ball). Все три начинаются со звука /b/.
- Пример: «A banana is yellow.» — «Банан жёлтый.»
- Викторина: «What does banana mean?» — варианты: Яблоко / Банан / Мяч; ответ после паузы 3 с — «Банан».
- Сцены: intro, bee, banana, ball, target_sound (сначала русская инструкция, затем английская озвучка звука), example, quiz, ending.
- Картинки: `assets/objects/bee.png`, `banana.png`, `ball.png` (генератор `asset_art.py`, реестр `assets/registry.json`). Сцена звука и викторина используют картинку первого слова (bee), пример — banana.
- YouTube: название и билингвальное описание с хештегами — в полях `youtube` JSON и в `description.txt` после сборки.

Сборка: Actions → «Сборка видео урока» → Run workflow → поле `lesson_file` = `lessons/lesson_002_B.json`.
