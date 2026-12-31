# Сайт «Звёздного патруля»

Статический лендинг игры (HTML/CSS/JS, без внешних зависимостей).

## Файлы

- `index.html` — исходник страницы, редактируется вручную; картинки и релиз подключены относительными путями.
- `assets/img/` — скриншоты игры и иконка.
- `download/` — копия готовой сборки `ZvezdnyiPatrul_v1.0.zip` и распакованная папка `ZvezdnyiPatrul/` (exe + README.txt + иконка).
- `zvezdnyi-patrul.html` — единый экспорт с встроенными картинками (data URL), для просмотра/передачи одним файлом; ссылки на скачивание в нём относительные и работают, пока файл лежит в этой папке.

## Команды

Сборка единого экспорта из исходника:

```
multitool-node --skill websites site.cjs bundle site/index.html site/zvezdnyi-patrul.html
```

Проверка:

```
multitool-node --skill websites site.cjs check site/zvezdnyi-patrul.html
```

Браузерная проверка (действия — в `actions.json` рядом со страницей при необходимости):

```
multitool-node --skill websites verify.cjs site/zvezdnyi-patrul.html --actions actions.json
```

Открыть локально: просто открыть `site/index.html` или `site/zvezdnyi-patrul.html` в браузере.
