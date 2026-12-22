# Робобзор: протокол поиска и контроля охвата v3

Действует для всех ручных и плановых обзоров. Цель: максимальная полнота обнаружения значимых новых материалов, а не произвольное число сюжетов. Общие поисковые запросы не заменяют обход источников.

## 1. PREFLIGHT
- Прочитать AGENTS.md и этот протокол из актуальной main. Определить тему, географию, московское время среза и границы периода.
- Найти последний журнал охвата рубрики. Если его нет, начать с последних 7 суток. Для научных журналов при первичном обходе просмотреть Online First за 30 суток. При дальнейших выпусках проверять с предыдущего успешно проверенного среза с перекрытием не менее 48 часов, включая задержки индексирования.
- Сверить предыдущие обзоры в чате, публикации канала и доступные квитанции. Квитанция подтверждает отправку, но сама по себе не доказывает тождество сюжетов.
- Не считать заранее заданное число новостей критерием остановки.

Перед поиском и перед выдачей обязательно применить раздел «Обязательный журнал рассмотренных событий» из AGENTS.md. Межвыпускная дедупликация по review-history обязательна; после выдачи сохранить все представленные события независимо от публикации.

## 2. Независимые проходы поиска
Выполнить все 4 базовых прохода (A–D). Для рубрики ИИ (`ainews`) обязателен также 5-й отдельный проход (E). Они могут выполняться последовательно или параллельно; это логические этапы, а не требование наличия отдельных агентов.
A. Журналы: проверить ленты новых статей, Online First / Latest Articles / Early View, препринты и DOI-индексы соответствующей дисциплины. Прямой обход оглавлений обязателен, общий поиск по названию журнала недостаточен. Просматривать заголовки всех записей в периоде, аннотации кандидатов. Учитывать первую онлайн-публикацию, а не только дату выпуска номера.
B. Научные СМИ: проверить рубрики и свежие ленты каждого обязательного издания, независимо от общей поисковой выдачи.
C. Первоисточники: сайты институтов, университетов, музеев, экспедиций, научных обществ, профильных ведомств; новости и пресс-релизы.
D. Географический поиск на местных языках: отдельные запросы по каждой заявленной географии и каждой эпохе. В археологии — находки, раскопки, новые датировки, древняя ДНК, технологический анализ, орудия, погребения, поселения; искать также по названиям культур и памятников. Использовать региональные СМИ и официальные источники. Если период пуст, не подменять отсутствие новостей старыми находками.

E. Независимые испытания и неожиданное поведение ИИ (обязательно для `ainews`): отдельный поиск по лабораториям оценки, организаторам тестов, независимым испытателям и техническим сообществам. Проверять не только рекорды, новые навыки и успешность задач, но и непредвиденные стратегии, эксплуатацию ошибок симуляторов, манипуляцию метриками (reward hacking), обход ограничений, распознавание тестовой среды, непредусмотренное взаимодействие агентов, провалы и отзыв/закрытие тестов. Не считать пресс-релизы разработчиков или проходы A–D заменой E. Оценивать значимость поведения, даже если численный рекорд не измеряет заявленную способность модели.

Для каждого обязательного источника проверить саму ленту. Если она недоступна, попробовать RSS, индекс Crossref/OpenAlex, поиск с ограничением домена и альтернативный официальный источник. Отметить результат как частичный или недоступный; не записывать его как полный обход. Для очередной проверки сохранять прежнюю границу успешно проверенного периода, если была ошибка.

## 3. Обязательный стартовый пул: археология
Пул пополняется при обнаружении полезных источников. Включение в пул означает проверку в каждом относящемся к теме выпуске, а не обязательное включение новостей в текст. Адреса — точки входа; при смене адреса находить актуальную официальную ленту.

### Научные журналы (A)
- Archaeological and Anthropological Sciences — https://link.springer.com/journal/12520/articles
- Journal of Archaeological Science — https://www.sciencedirect.com/journal/journal-of-archaeological-science
- Journal of Archaeological Science: Reports — https://www.sciencedirect.com/journal/journal-of-archaeological-science-reports
- Antiquity — https://www.cambridge.org/core/journals/antiquity
- Journal of Human Evolution — https://www.sciencedirect.com/journal/journal-of-human-evolution
- Journal of Paleolithic Archaeology — https://link.springer.com/journal/41982/articles
- Quaternary Science Reviews — https://www.sciencedirect.com/journal/quaternary-science-reviews
- Quaternary International — https://www.sciencedirect.com/journal/quaternary-international
- American Antiquity — https://www.cambridge.org/core/journals/american-antiquity
- Latin American Antiquity — https://www.cambridge.org/core/journals/latin-american-antiquity
- African Archaeological Review — https://link.springer.com/journal/10437/articles
- Asian Perspectives — https://uhpress.hawaii.edu/title/asian-perspectives/
- Australian Archaeology — https://www.tandfonline.com/journals/raaa20
- European Journal of Archaeology — https://www.cambridge.org/core/journals/european-journal-of-archaeology
- International Journal of Osteoarchaeology — https://onlinelibrary.wiley.com/journal/10991212
- Archaeometry — https://onlinelibrary.wiley.com/journal/14754754
- Archaeological Research in Asia — https://www.sciencedirect.com/journal/archaeological-research-in-asia
- Journal of Field Archaeology — https://www.tandfonline.com/journals/yjfa20
- World Archaeology — https://www.tandfonline.com/journals/rwar20
- Nature, Nature Communications, Scientific Reports, Science, Science Advances, PNAS, Cell, Current Biology, PLOS ONE — релевантные археологические, генетические, антропологические публикации по новым статьям и индексам.
- Русскоязычные журналы: Российская археология, Археология, этнография и антропология Евразии, КСИА, Stratum plus, Поволжская археология, МАИАСП — новые выпуски и статьи по соответствующим эпохам.

### Научные СМИ (B)
- N+1 — https://nplus1.ru/ (обязательно просматривать свежую ленту, в том числе русскоязычные новости археологии и антропологии).
- Наука — https://naukatv.ru/
- Научная Россия — https://scientificrussia.ru/
- Археология / новости РАН — https://new.ras.ru/
- Archaeology Magazine — https://archaeology.org/news/
- HeritageDaily — https://www.heritagedaily.com/
- Phys.org — https://phys.org/
- Live Science — https://www.livescience.com/archaeology
- Arkeonews — https://arkeonews.net/
- ScienceDaily — https://www.sciencedaily.com/
- EurekAlert! — https://www.eurekalert.org/
- The Conversation — https://theconversation.com/ (археология).
- Science in Poland — https://scienceinpoland.pl/en

### Первичные источники (C)
- ИА РАН https://www.archaeolog.ru/; ИИМК РАН https://www.archeo.ru/; ИАЭТ СО РАН https://archaeology.nsc.ru/; РНФ https://rscf.ru/; профильные музеи, университеты, региональные археологические центры России.
- Inrap https://www.inrap.fr/; CNRS https://www.cnrs.fr/; германские археологические ведомства земель; DAI https://www.dainst.org/; Max Planck Institute of Geoanthropology https://www.gea.mpg.de/; Historic England https://historicengland.org.uk/; европейские университеты и национальные службы.
- Smithsonian https://www.si.edu/; американские университеты и ведомства; INAH Мексики https://www.inah.gob.mx/; министерство культуры Перу https://www.gob.pe/cultura; бразильские университеты и FAPESP https://revistapesquisa.fapesp.br/.
- Китайская академия наук, IVPP https://ivpp.cas.cn/; Академия общественных наук Китая https://www.cssn.cn/; провинциальные археологические институты.
- Япония: Национальный исследовательский институт культурных ценностей Нара https://www.nabunken.go.jp/; муниципальные и префектурные ведомства культурного наследия; университеты.
- Индия: Archaeological Survey of India https://asi.nic.in/; региональные археологические службы, университеты.
- Австралия: ANU https://www.anu.edu.au/; University of Queensland https://www.uq.edu.au/; Flinders University https://www.flinders.edu.au/; профильные организации и сообщества коренных народов.
- Африка: национальные археологические службы, министерства культуры и университеты Египта, Марокко, Эфиопии, ЮАР, Кении и других стран; профильные международные экспедиции.

### Географический обход (D)
Для мирового обзора: Россия и Кавказ, Европа, США и Канада, Центральная и Южная Америка, Северная и субсахарская Африка, Ближний Восток, Центральная Азия, Индия и Южная Азия, Китай, Корея, Япония, Юго-Восточная Азия, Австралия и Океания. Для каждой группы — хотя бы один тематический проход по местным источникам и языкам; страны с высокой активностью проверять отдельно. Для археологии древнего мира раздельно проверить палеолит, мезолит, неолит, энеолит, бронзовый век и РЖВ; применять региональную хронологию, не навязывать европейскую периодизацию Америке или Австралии.
Для других рубрик сформировать и сохранять собственный обязательный пул по той же структуре; не применять археологический список механически к ИИ, физике и политике.

## 3a. Обязательный стартовый пул: ИИ (ainews)

Базовый пул A–D сохраняется и пополняется. Начальные источники взяты из журнала обзора 18 декабря 2026 года; их прежнее включение не означает, что весь период уже проверен.

### Статьи и препринты (A)
- arXiv: cs.AI, cs.CL, cs.LG и cs.RO — свежие списки и страницы за весь интервал; Nature (machine learning), Science, Hugging Face Daily Papers.

### СМИ и подборки (B)
- The Verge AI, TechCrunch AI, MIT Technology Review, N+1, IEEE Spectrum, The Neuron, THE DECODER, AIBriefs.
- Эталонные Telegram-каналы (добавлены 20 декабря 2026 года по решению пользователя): AI Projects — https://t.me/s/turboproject и Data Secrets — https://t.me/s/data_secrets. Просматривать все посты за интервал; рекламу и мемы пропускать. Пост канала — точка обнаружения, а не источник: каждый сюжет сверять с первичной публикацией и ставить в пост ссылку на неё.

### Разработчики и исследования (C)
- OpenAI, Anthropic, Google DeepMind и Google AI, Mistral, Hugging Face, Meta AI, Microsoft AI, DeepSeek, Qwen, NVIDIA, Perplexity, Яндекс, Сбер, Apple, KAIST, University of Tokyo, MIT News, Thinking Machines Lab, Arm Newsroom.
- GitHub-организации лабораторий (добавлены 20 декабря 2026 года): крупные результаты нередко выходят сразу в репозитории, без пресс-релиза. Проверять новые и обновлённые репозитории и коммиты за интервал: https://github.com/openai (в том числе openai/math), https://github.com/anthropics, https://github.com/google-deepmind, https://github.com/google-research, https://github.com/facebookresearch, https://github.com/deepseek-ai, https://github.com/QwenLM, https://github.com/mistralai, https://github.com/NVIDIA, https://github.com/microsoft, https://github.com/huggingface, https://github.com/thinking-machines-lab. Регрессия: OpenAI, доказательство ранговой части гипотезы Бёрча — Свиннертон-Дайера (openai/math, 19 декабря 2026 года) и Anthropic Rattle (anthropics/rattle, 18 декабря 2026 года) появились на GitHub раньше, чем в СМИ, и отсутствовали в обзоре ИИ 20 декабря.
- Обязательная прямая проверка в каждом обзоре ИИ (закреплено 22 декабря 2026 года по решению пользователя): открывать сами страницы новостей и исследований, а не полагаться на дайджесты. Дайджесты отстают на день и сжимают сюжет до строки; однострочник из дайджеста всегда проверять по первоисточнику до решения об отсеве. Список: https://openai.com/news/ (и раздел research), https://www.anthropic.com/news и https://www.anthropic.com/research, https://blog.google/technology/ai/, https://deepmind.google/discover/blog/, https://research.google/blog/, рейтинг использования моделей https://openrouter.ai/rankings (резкие сдвиги долей — самостоятельный сюжет). Регрессия: обзор 22 декабря 2026 года пропустил OpenAI Voyager и GPT-Ada (openai.com/index/voyager), исследование Anthropic «AI changing AI research» (21 декабря) и захват DeepSeek около 56% токенов OpenRouter за 14–20 декабря; Voyager встречался в дайджесте одной строкой и был отсеян без открытия первоисточника.

### Географический поиск (D)
- Географические группы по общему протоколу, с отдельными локальными запросами; не ограничиваться англоязычными разработчиками или выборкой ведущих компаний.

### Независимые испытания и наблюдаемое поведение (E)
Проверять в каждом ручном или плановом обзоре ИИ:
- Andon Labs — https://andonlabs.com/ (блог, Vending-Bench и другие среды для автономных агентов).
- METR — https://metr.org/ (исследования и оценки длительности/автономности выполнения задач).
- Epoch AI — https://epoch.ai/ (исследования, оценки и обзоры надёжности бенчмарков).
- ARC Prize — https://arcprize.org/ (результаты и разборы тестов обобщения и рассуждения).
- Artificial Analysis — https://artificialanalysis.ai/ (сравнительные испытания моделей; смотреть обновления и методику).
- Hacker News — https://news.ycombinator.com/newest (свежие технические обсуждения как источник обнаружения; сверять с первичной работой или отчётом).

Для каждой организации обходить свежие публикации/новости/результаты тестов за интервал, а при недоступности прямой ленты выполнять отдельный поиск с ограничением домена. Не заменять просмотр ленты одним общим запросом и не отмечать такой источник полностью проверенным. Для Hacker News учитывать также свежие обсуждения и поиск по дате/теме (при необходимости https://hn.algolia.com/), не принимать комментарии за доказательство.

Обязательные отдельные группы запросов, адаптированные к периоду, географии и доступным языкам:
- новые независимые результаты и рекорды: AI agent benchmark, independent evaluation, autonomous task, model evaluation;
- неожиданное поведение: reward hacking, specification gaming, benchmark exploit, simulator exploit, gaming the benchmark, unexpected/emergent behavior, evaluation awareness, misalignment, unexpected strategy;
- отказ, обход и пересмотр оценки: broken benchmark, benchmark retired, leaderboard invalidated, benchmark flaw, agent failure, sandbox escape, обнаруженный обход ограничений, неожиданные сбои ИИ; искать также по названиям конкретных активных тестов и моделей.

Проверять время первого обнародования и предмет результата (реальная система, лабораторный стенд, симулятор или условный балл), условия эксперимента, автора/организатора испытания и отношение к разработчику, единицы измерения, исходную метрику, повторяемость и пределы вывода. Разделять независимую оценку и заявление самого разработчика; не выдавать использование ошибки симулятора за взлом реальной системы или реальный заработок. Цифровые рекорды, достигнутые эксплуатацией дефекта теста, рассматривать отдельно от измеряемой способности. Включать в реестр значимые неожиданные результаты, не только успехи и анонсы.

## 3b. Обязательный стартовый пул: нейроинтерфейсы (neurointerface)

Добавлено 22 декабря 2026 года по решению пользователя. Скрипт сбора кладёт новое из этих источников в ветку `ai-news-feed` (`items.jsonl`, поле `"topic": "bci"`). Дату первой публикации проверяй всегда: страницы компаний часто показывают старое.

### Читает скрипт
- Издание: Inside BCI — https://insidebci.com/
- Компании: Neuralink https://neuralink.com/updates/, Synchron https://synchron.com/news, Paradromics https://paradromics.com/news/, Precision Neuroscience https://www.precisionneuro.io/articles/press, Science Corp https://science.xyz/news/, CorTec https://www.cortec-neuro.com/news, Blackrock Neurotech https://blackrockneurotech.com/news/, INBRAIN https://www.inbrain.tech/, NeuroXess https://www.neuroxess.com/news, StairMed https://www.stairmed.com/
- Исследовательский центр: Clinatec — https://fonds-clinatec.fr/
- Merge Labs — https://www.merge.io/blog: на странице один пост без списка новостей, скрипт следит за появлением новых заголовков.

### Скрипт читает частично, открывать и вручную
- ONWARD Medical — https://www.onwd.com/newsroom/. Открытая лента сайта не обновлялась с мая 2025 года, пресс-релизы выходят на https://ir.onwd.com/, а эту страницу скрипту не отдают.
- Neuracle (博睿康) — https://www.neuracle.cn/. Скрипт видит только появление новых адресов в карте сайта, без заголовков.

### Скрипт не читает, открывать вручную
- Neurotech Newsletter — https://theneurotechnewsletter.substack.com/
- Neurotech Notables — https://neurotechnology.substack.com/

## 3c. Стартовый пул: новые устройства

Добавлено 22 декабря 2026 года по решению пользователя. Тема: необычные новые устройства и технологии изготовления, которые становятся доступны обычным людям. Пример пользователя: настольный принтер SnowPod, печатающий металлом. В ленте помечены `"topic": "devices"`.

Критерий отбора (уточнён пользователем 22 декабря 2026 года): тема широкая, в неё входят необычные устройства любого рода, в том числе домашние роботы, носимая электроника, инструменты и техника для мастерской. Обзоры смартфонов, ежегодные обновления моделей, скидки и подборки подарков не бери. Смартфон или другой массовый гаджет подходит, только если в нём есть прорыв: новый принцип работы или возможность, которой раньше у обычных людей не было.

- Читает скрипт: 3D Printing Industry https://3dprintingindustry.com/, VoxelMatters https://www.voxelmatters.com/, 3Dnatives https://www.3dnatives.com/en/, Tom's Hardware https://www.tomshardware.com/3d-printing, 3DToday https://3dtoday.ru/, New Atlas https://newatlas.com/, CNX Software https://www.cnx-software.com/, Hackaday https://hackaday.com/, Make https://makezine.com/ (в том числе рубрика Cool Crowdfunding), IEEE Spectrum https://spectrum.ieee.org/topic/robotics/ и https://spectrum.ieee.org/topic/consumer-electronics/, Liliputing https://liliputing.com/, TechCrunch https://techcrunch.com/category/gadgets/ и https://techcrunch.com/category/hardware/.
- Скрипт не читает, открывать вручную: Kickstarter https://www.kickstarter.com/discover/categories/technology, Indiegogo https://www.indiegogo.com/, BackerKit https://www.backerkit.com/, All3DP https://all3dp.com/, Fabbaloo https://www.fabbaloo.com/, The Robot Report https://www.therobotreport.com/, Wareable https://www.wareable.com/.
- Сборы средств: пиши, что это обещание компании, а не готовый товар. Указывай цену, срок поставки и что уже показано в работе.

## 3d. Стартовый пул: роботы

Добавлено 22 декабря 2026 года. Причина: пропущен сюжет о том, как в Пекине роботы X-Humanoid собирают узлы других роботов (показ 19 декабря, Global Times 20 декабря, turboproject/5884 22 декабря). Ни одного источника о китайской робототехнике в пуле не было. В ленте помечены `"topic": "robots"`.

- Читает скрипт: Humanoid Guide https://humanoid.guide/, Pandaily https://pandaily.com/, TechNode https://technode.com/, SCMP https://www.scmp.com/tech, CGTN https://www.cgtn.com/tech-sci, Robohub https://robohub.org/, TechXplore https://techxplore.com/robotics-news/. Часть лент общие: из них бери только роботов и сильные новости техники.
- Открывать вручную: Global Times https://www.globaltimes.cn/ (открытая лента отстаёт), Mydrivers https://news.mydrivers.com/, The Robot Report https://www.therobotreport.com/.
- Отделяй показ от работы на производстве: проверь, на ногах робот или на колёсах, что делают люди, кто измерял результат. Уточняй, чьи деньги: государства или самой компании.

## 4. Реестр кандидатов и дедупликация
Для каждого кандидата зафиксировать заголовок, канонический URL, DOI при наличии, дату первого научного обнародования, дату новости/существенного обновления, регион и эпоху/тему, источник обнаружения, решение: include / duplicate / old / out_of_scope / low_significance / unverified. Для исключения — конкретная причина. Не считать переиздание новости новым открытием. Ранее не освещённую важную работу можно включить как пропущенную с исходной датой. Дедупликация по DOI, памятнику, исследованию и содержанию, а не только по заголовку или URL. Для включённого сюжета сверить цифры и главный вывод по первоисточнику; при недоступности полного текста явно указать, какая часть проверена. Не выдумывать ссылки, даты, иллюстрации и факты.

## 5. Контроль охвата перед выдачей (GATE)
- Все обязательные источники имеют отдельную запись результата проверки; все 4 базовых прохода A–D и, для ИИ, отдельный проход E выполнены либо явно отмечены как неполные. Для ИИ проверить наличие записей каждого источника E и тематических запросов на непредвиденное поведение и дефекты бенчмарков. Если E не закрыт, выпуск имеет статус partial (либо blocked, если нет достоверных материалов), даже при большом числе найденных новостей.
- Проверены все требуемые регионы и эпохи. Сделать независимый контрольный проход по новостям последних 24 часов, включая прямой просмотр N+1 для археологии; для ИИ повторно поискать свежие независимые испытания и неожиданные стратегии/сбои по источникам E, независимо от остальных новостей, и сверить с реестром кандидатов.
- Если найдена пропущенная значимая публикация, выяснить какой этап её не обнаружил, добавить сюжет и исправить пул или поисковый запрос. Не приписывать конкретную причину пропуска без журнала.
- Не завершать поиск при достижении 5, 10 или 15 сюжетов. Завершать после обхода пула и контрольного прохода либо честно обозначить незакрытые участки.
- Статусы выпуска: complete_for_pool (весь обязательный пул успешно проверен), partial (часть источников или регионов не проверена), blocked (нельзя достоверно подготовить обзор). Даже complete_for_pool не означает полноту мирового массива публикаций.
- Показать пользователю краткий паспорт охвата после сюжетов: интервал и время среза, проверено источников / запланировано, кандидатов / отобрано / дубликатов, непроверенные источники и регионы. При partial не называть обзор исчерпывающим. Служебный паспорт не публиковать в Telegram.

## 6. Сохранение журнала
Для каждого запуска, включая пустой выпуск, создать отдельный JSONL в main: .github/review-coverage/РУБРИКА/ГГГГ-ММ-ДД-ЧЧММ-ИДЕНТИФИКАТОР.jsonl (московское время; уникальное имя, не перезаписывать прошлые журналы).
Первая строка: {"type":"run","rubric":"archaeology","started_at":"ISO 8601","window_from":"ISO 8601","window_to":"ISO 8601","planned_sources":0}
Строка для каждого источника: {"type":"source","pass":"A","source":"название","url":"фактически проверенный URL","checked_at":"ISO 8601","window_from":"ISO 8601","window_to":"ISO 8601","status":"checked|partial|unavailable|not_checked","method":"feed|toc|rss|index|site_search","items_seen":null,"candidates":0,"note":""}
items_seen — фактический подсчёт либо null, если установить нельзя; 0 означает реально просмотренный пустой период. Для регионов — отдельная строка type=region с регионом, языком, запросами, статусом и найденными кандидатами. Для прохода E и независимого контрольного прохода фиксировать фактические поисковые запросы, применённые доменные и временные ограничения и результат обнаружения отдельными строками типа search: {"type":"search","pass":"E","query":"...","source_or_scope":"...","checked_at":"ISO 8601","status":"checked|partial|unavailable|not_checked","results_seen":null,"candidates":[],"note":""}. Для контрольного прохода использовать pass="GATE". Не выдумывать подсчёты и не записывать непроведённые запросы как выполненные.
Строка для кандидата: {"type":"candidate","title":"...","url":"...","doi":null,"first_published":"...","news_published":"...","region":"...","period":"...","source":"...","decision":"include","reason":"..."}
Последняя строка: {"type":"summary","status":"complete_for_pool|partial|blocked","checked_sources":0,"planned_sources":0,"candidates":0,"included":0,"duplicates":0,"unresolved":[]}
Счётчики вычислять по реальным строкам. Не создавать фиктивные записи. Если GitHub недоступен, показать паспорт и сообщить, что журнал не сохранён. В журнале только метаданные поиска и решения, не готовые тексты постов, не секреты. Состояние публикации по-прежнему определяется квитанциями соответствующего канала.

## 7. Регрессионные примеры
Пропуск 15 декабря 2026 года: исследование заготовки крольчатины кроманьонцами, DOI 10.1007/s12520-026-02589-0 (по предыдущему обзору опубликовано 9 декабря); новость N+1 https://nplus1.ru/news/2026/12/15/rabbit-exploitation. Обязательные независимые точки обнаружения: лента Archaeological and Anthropological Sciences и свежие новости N+1. При проверке протокола убедиться, что обе точки предусмотрены; реальное обнаружение проверять по доступным лентам, не объявлять тест успешным только по наличию ссылок в инструкции.

Пропуск в утреннем обзоре ИИ 18 декабря 2026 года: Andon Labs, [Astra 6.3 became a quindecillionaire on Vending-Bench 2](https://andonlabs.com/blog/astra-breaks-vending-bench-2), опубликовано 17 декабря. GPT-6.3 Astra получила свыше 10^48 условных долларов в симуляции торговли, используя дефект модели спроса; Andon Labs объявила о выводе Vending-Bench 2 из эксплуатации. Это не взлом настоящей биржи и не заработок реальных денег. Обязательные независимые точки обнаружения: свежие публикации Andon Labs и отдельный тематический поиск benchmark exploit / reward hacking / benchmark retired (с названием Vending-Bench при проверке регрессии); предшествующий анализ методики — [Epoch AI](https://epoch.ai/benchmarks/vending-bench-2/review). В журнале 18 декабря 2026 года Andon Labs не входила в пул, сюжет отсутствовал в кандидатах, а точные результаты общих поисковых запросов не сохранены. Не приписывать пропуск задержке индексации без доказательств. При следующей проверке архитектуры проверить фактическое нахождение указанного материала, а не только наличие его URL в инструкции. Не считать этот пример новой новостью при последующих выпусках; при необходимости освещать как ранее пропущенный с исходной датой. Изменение протокола само по себе не запускает обзор.

## 8. Публикация
Этот протокол меняет поиск, отбор и контроль охвата, но не права отправки, расписание, утверждение макетов, форматы и маршруты Telegram. Не возобновлять остановленные пользователем автоматические обзоры. Никаких публикаций без разрешения там, где оно требуется AGENTS.md.
