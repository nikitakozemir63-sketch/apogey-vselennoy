# Сайт «Апогей Вселенной»

Статический лендинг игры (HTML/CSS/JS, без внешних зависимостей).

## Файлы

- `index.html` — исходник страницы, редактируется вручную; картинки и релиз подключены относительными путями.
- `assets/img/` — скриншоты игры и иконка.
- `download/` — копия готовой сборки `ApogeyVselennoy_v1.0.zip` и распакованная папка `ApogeyVselennoy/` (exe + README.txt + иконка).
- `apogey-vselennoy.html` — единый экспорт с встроенными картинками (data URL), для просмотра/передачи одним файлом; ссылки на скачивание в нём относительные и работают, пока файл лежит в этой папке.

## Команды

Сборка единого экспорта из исходника:

```
multitool-node --skill websites site.cjs bundle site/index.html site/apogey-vselennoy.html
```

Проверка:

```
multitool-node --skill websites site.cjs check site/apogey-vselennoy.html
```

Браузерная проверка (действия — в `actions.json` рядом со страницей при необходимости):

```
multitool-node --skill websites verify.cjs site/apogey-vselennoy.html --actions actions.json
```

Открыть локально: просто открыть `site/index.html` или `site/apogey-vselennoy.html` в браузере.
