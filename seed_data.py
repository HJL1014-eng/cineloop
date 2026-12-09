"""片庫資料：2026 年 11 月～12 月初的真實院線電影與串流新作。

資料來源（整理於 2026-12-07）：
  - 台灣院線：如履的電影筆記 2026 年 11 月片單、TVBS 女人我最大 11 月上映片單
  - 串流新作：What's on Netflix、TV Guide 2026 年 11 月串流指南
劇情簡介為本站自行改寫的一句話介紹。
串流平台的台灣上架情況、院線場次請以各平台與戲院公告為準。
正式營運時可改接 TMDB API 自動更新。
"""

PLATFORMS = [
    # code, 名稱, 月費(台幣), 品牌色, 導流網址（CPA 追蹤用）
    ("netflix", "Netflix", 390, "#e50914", "https://www.netflix.com/"),
    ("disney", "Disney+", 270, "#113ccf", "https://www.disneyplus.com/"),
    ("hbogo", "HBO GO", 190, "#5822b4", "https://www.hbogoasia.tw/"),
    ("friday", "friDay影音", 289, "#f6a500", "https://video.friday.tw/"),
    ("kktv", "KKTV", 149, "#11b3a6", "https://www.kktv.me/"),
    ("prime", "Prime Video", 199, "#00a8e1", "https://www.primevideo.com/"),
    ("catchplay", "CATCHPLAY+", 180, "#ef4a3a", "https://www.catchplay.com/"),
    ("cinema", "院線", 0, "#1d1a16", "https://www.atmovies.com.tw/movie/now/"),
]

CINEMA = [("cinema", "cinema", 0, None)]

# availability: (平台, 方式 sub=訂閱內含 / rent=單次租借 / cinema=院線, 租借價格, 距下架天數 or None)
TITLES = [
    # ---------------- 台灣院線（11 月上映） ----------------
    dict(title="哥吉拉-0.0", original="Godzilla Minus Zero", released="2026-11-06", kind="電影",
         genres="科幻,動作,怪獸", director="山崎貴", cast="神木隆之介,濱邊美波", hue=200,
         synopsis="日本在哥吉拉肆虐後努力重建，怪獸卻再次現身，倖存者被迫再度面對絕望。",
         availability=CINEMA),
    dict(title="名偵探柯南 第30號殺人事件", original="Detective Conan", released="2026-11-06", kind="電影",
         genres="動畫,推理", director="鎌仲史陽", cast="高山南,山崎和佳奈,小山力也", hue=215,
         synopsis="新版紙鈔引發偽鈔案，柯南一行人被捲入全國規模的調查。",
         availability=CINEMA),
    dict(title="老千：惡魔之歌", original="TAZZA: The Song of Beelzebub", released="2026-11-06", kind="電影",
         genres="犯罪,劇情", director="崔國熙", cast="卞約漢,盧載沅,三吉彩花", hue=10,
         synopsis="同名的兩個朋友因背叛反目，被出賣的一方拜師傳奇老千，要在賭桌上討回一切。",
         availability=CINEMA),
    dict(title="搶銀行先修班", original="How to Rob a Bank", released="2026-11-13", kind="電影",
         genres="動作,犯罪", director="David Leitch", cast="Nicholas Hoult,Zoë Kravitz,Anna Sawai", hue=30,
         synopsis="一群邊搶銀行邊直播的劫匪引來 FBI 追查，他們卻決定再幹一票更大的。",
         availability=CINEMA),
    dict(title="聖誕驚奇夜", original="Ebenezer: A Christmas Carol", released="2026-11-13", kind="電影",
         genres="奇幻,家庭", director="Ti West", cast="Johnny Depp,Rupert Grint,Andrea Riseborough", hue=140,
         synopsis="改編狄更斯經典：吝嗇老人在聖誕夜被三個幽靈帶回過去、現在與未來。",
         availability=CINEMA),
    dict(title="告別的年代", original="The Age of Goodbyes", released="2026-11-13", kind="電影",
         genres="劇情,愛情", director="楊毅恆", cast="宋芸樺,邱士縉,劉子銓", hue=330,
         synopsis="改編黎紫書小說：90 年代馬來西亞的孤獨少年，在一本神祕小說裡發現自己與 60 年代一段愛情的連結。",
         availability=CINEMA),
    dict(title="黑潮", original="Dead Tide", released="2026-11-13", kind="電影",
         genres="劇情", director="池家慶", cast="陳澤耀,李沐", hue=190,
         synopsis="兩個孤立又受傷的年輕人在馬來西亞漁村相遇，慢慢建立起溫柔的羈絆。",
         availability=CINEMA),
    dict(title="有用的人", original="To be Ordinary", released="2026-11-13", kind="電影",
         genres="劇情,家庭", director="李芸嬋", cast="楊一展,張詩盈", hue=40,
         synopsis="一場車禍讓年輕人無法行走，也把疏離的家人重新拉在一起。",
         availability=CINEMA),
    dict(title="飢餓遊戲：黎明收割", original="The Hunger Games: Sunrise on the Reaping", released="2026-11-20",
         kind="電影", genres="科幻,動作", director="Francis Lawrence",
         cast="Joseph Zada,Elle Fanning,Ralph Fiennes", hue=20,
         synopsis="《飢餓遊戲》前傳：少年黑密契被迫參加第 50 屆飢餓遊戲。（11/20 為北美上映日）",
         availability=CINEMA),
    dict(title="黑球", original="The Black Ball", released="2026-11-20", kind="電影",
         genres="劇情", director="Javier Ambrossi,Javier Calvo", cast="Glenn Close,Penélope Cruz", hue=270,
         synopsis="以一顆黑球的投票儀式串起三個時代，描繪戰爭與壓迫下的同志人生。",
         availability=CINEMA),
    dict(title="善男信女", original="We Are Born Good", released="2026-11-20", kind="電影",
         genres="劇情,喜劇", director="—", cast="鍾雪瑩,彭秀慧,楊偉倫", hue=50,
         synopsis="一張搞砸的外賣單讓茶餐廳老闆與兼職員工結仇，直到身邊人的傷害讓兩人成了彼此的依靠。",
         availability=CINEMA),
    dict(title="偵戰", original="", released="2026-11-20", kind="電影",
         genres="警匪,動作", director="孔令政", cast="古天樂,任達華", hue=0,
         synopsis="嫌犯從拘留室消失後陳屍警局檔案室，凶彈竟來自警探自己的配槍，他必須洗清嫌疑。",
         availability=CINEMA),
    dict(title="紙老虎", original="Paper Tiger", released="2026-11-20", kind="電影",
         genres="犯罪,劇情", director="James Gray", cast="Adam Driver,Scarlett Johansson,Miles Teller", hue=35,
         synopsis="追逐美國夢的兩兄弟捲入俄羅斯黑幫的陰謀，家庭與兄弟情都面臨考驗。",
         availability=CINEMA),
    dict(title="重返巔峰北壁", original="Back on North Face", released="2026-11-20", kind="紀錄片",
         genres="紀錄片,運動", director="王一訢", cast="徐耀群,Patrick Lindsay", hue=160,
         synopsis="記錄台灣攀登者徐耀群與加拿大夥伴 Patrick Lindsay 挑戰玉山東峰北壁的故事。",
         availability=CINEMA),
    dict(title="歡迎光臨魔法秘境", original="Hexed", released="2026-11-26", kind="電影",
         genres="動畫,奇幻,冒險", director="Fawn Veerasunthorn,Jason Hand", cast="—", hue=290,
         synopsis="叛逆少女比莉意外釋放魔法，被捲入隱藏的魔法世界，也揭開家族的祕密。",
         availability=CINEMA),
    dict(title="門當父不對之親家駕到", original="Focker-In-Law", released="2026-11-27", kind="電影",
         genres="喜劇,家庭", director="John Hamburg", cast="Robert De Niro,Ben Stiller", hue=55,
         synopsis="《門當父不對》系列新作：岳父疑心病又犯，一心想拆散新人，結果引發一連串家庭鬧劇。",
         availability=CINEMA),
    dict(title="大搜查線 N.E.W.", original="Bayside Shakedown N.E.W.", released="2026-11-27", kind="電影",
         genres="警匪,動作", director="本廣克行", cast="織田裕二,趣里,白洲迅", hue=225,
         synopsis="大規模綁架案向刑警青島俊作勒贖，同時警方開始讓 AI 決定辦案的優先順序。",
         availability=CINEMA),
    dict(title="晚窒息", original="Suffocation", released="2026-11-27", kind="電影",
         genres="恐怖,驚悚", director="詹家維,張佑維", cast="姚愛寗,王渝屏,初孟軒", hue=300,
         synopsis="一起死亡事件喚醒泳池傳說，學校晚自習變成被詛咒的惡夢；號稱台灣首部一鏡到底恐怖片。",
         availability=CINEMA),

    # ---------------- 串流新作（11 月） ----------------
    dict(title="The Devil's Plan 第三季", original="The Devil's Plan Season 3", released="2026-11-10",
         kind="實境節目", genres="實境,益智", director="—", cast="—", hue=0,
         synopsis="16 名玩家在封閉空間裡鬥智，爭奪獎金與名聲的韓國實境競賽。",
         availability=[("netflix", "sub", 0, None)]),
    dict(title="魔戒：力量之戒 第三季", original="The Lord of the Rings: The Rings of Power Season 3",
         released="2026-11-11", kind="影集", genres="奇幻,冒險", director="J.D. Payne,Patrick McKay",
         cast="Morfydd Clark,Charlie Vickers,Robert Aramayo", hue=45,
         synopsis="索倫開始鍛造至尊魔戒，中土世界的良善勢力集結對抗。",
         availability=[("prime", "sub", 0, None)]),
    dict(title="ChiaroScuro", original="ChiaroScuro", released="2026-11-11", kind="影集",
         genres="犯罪,懸疑", director="—", cast="—", hue=260,
         synopsis="擅長識破贗品的藝術顧問與警探聯手，追捕模仿名畫佈置凶案現場的殺手（義大利影集）。",
         availability=[("netflix", "sub", 0, None)]),
    dict(title="Avedon", original="Avedon", released="2026-11-11", kind="紀錄片",
         genres="紀錄片,攝影", director="Ron Howard", cast="—", hue=0,
         synopsis="從大量檔案資料回看攝影大師 Richard Avedon 的人生與作品。",
         availability=[("netflix", "sub", 0, None)]),
    dict(title="Madden", original="Madden", released="2026-11-18", kind="電影",
         genres="傳記,運動", director="—", cast="Nicolas Cage", hue=120,
         synopsis="描繪美式足球傳奇教練與球評 John Madden 的人生。",
         availability=[("prime", "sub", 0, None)]),
    dict(title="波西傑克森 第三季", original="Percy Jackson and the Olympians Season 3", released="2026-11-20",
         kind="影集", genres="奇幻,冒險", director="—", cast="Walker Scobell,Leah Sava Jeffries,Aryan Simhadri",
         hue=205, synopsis="半神少年波西與夥伴展開新一季的希臘神話冒險。",
         availability=[("disney", "sub", 0, None)]),
    dict(title="銀翼殺手 2099", original="Blade Runner 2099", released="2026-11-25", kind="影集",
         genres="科幻,賽博龐克", director="—", cast="Michelle Yeoh,Hunter Schafer", hue=180,
         synopsis="《銀翼殺手 2049》50 年後，年邁的複製人銀翼殺手與暗中是逃亡人類的新搭檔，聯手追捕叛變的仿生人。",
         availability=[("prime", "sub", 0, None)]),
]

# 情境標籤（以作品類型與觀影情境為主；上線後由社群持續新增）
TAGS = {
    "哥吉拉-0.0": ["怪獸片", "大銀幕必看"],
    "名偵探柯南 第30號殺人事件": ["日本動畫", "燒腦推理"],
    "老千：惡魔之歌": ["韓國電影", "節奏緊湊"],
    "搶銀行先修班": ["爽片", "節奏緊湊"],
    "聖誕驚奇夜": ["聖誕應景", "全家一起看"],
    "告別的年代": ["文學改編", "後勁很強"],
    "黑潮": ["影展片", "後勁很強"],
    "有用的人": ["國片", "家庭"],
    "飢餓遊戲：黎明收割": ["系列前傳", "大銀幕必看"],
    "黑球": ["影展片", "LGBTQ"],
    "善男信女": ["港片", "金馬入圍"],
    "偵戰": ["港片", "警匪"],
    "紙老虎": ["影展片", "犯罪"],
    "重返巔峰北壁": ["國片", "紀錄片"],
    "歡迎光臨魔法秘境": ["迪士尼動畫", "全家一起看"],
    "門當父不對之親家駕到": ["喜劇", "系列續集"],
    "大搜查線 N.E.W.": ["日本電影", "系列續集"],
    "晚窒息": ["國片", "恐怖片"],
    "The Devil's Plan 第三季": ["韓綜", "燒腦推理"],
    "魔戒：力量之戒 第三季": ["史詩奇幻", "週末一口氣追完"],
    "ChiaroScuro": ["歐洲影集", "燒腦推理"],
    "Avedon": ["紀錄片", "藝術"],
    "Madden": ["運動", "傳記"],
    "波西傑克森 第三季": ["全家一起看", "週末一口氣追完"],
    "銀翼殺手 2099": ["賽博龐克", "週末一口氣追完"],
}

DEMO_PASSWORD = "demo1234"
DEMO_USERS = [
    ("alice", "Alice 愛追劇", "🎬"),
    ("bob", "Bob 熬夜王", "🦉"),
    ("carol", "Carol 懸疑控", "🔍"),
]

# 示範優惠碼：(代碼, 說明, 類型, 數值, 可用次數 None=不限, 是否限首購)
COUPONS = [
    ("WELCOME50", "新會員首次訂閱 5 折", "percent", 50, None, 1),
    ("STUDENT30", "學生方案折抵 NT$30", "amount", 30, 100, 0),
]

# 製作地區（搜尋頁「地區」篩選用）。只填有把握的；資料不確定的作品不列入（資料庫存 NULL，不出現在任何地區）
#   告別的年代、黑潮：馬來西亞相關製作，製作地區不確定，先不分類
REGION_OF = {
    "哥吉拉-0.0": "日本", "名偵探柯南 第30號殺人事件": "日本", "大搜查線 N.E.W.": "日本",
    "老千：惡魔之歌": "韓國", "The Devil's Plan 第三季": "韓國",
    "善男信女": "香港", "偵戰": "香港",
    "晚窒息": "台灣", "重返巔峰北壁": "台灣", "有用的人": "台灣",
    "搶銀行先修班": "歐美", "聖誕驚奇夜": "歐美", "飢餓遊戲：黎明收割": "歐美", "黑球": "歐美", "紙老虎": "歐美",
    "歡迎光臨魔法秘境": "歐美", "門當父不對之親家駕到": "歐美", "魔戒：力量之戒 第三季": "歐美",
    "ChiaroScuro": "歐美", "Avedon": "歐美", "Madden": "歐美", "波西傑克森 第三季": "歐美", "銀翼殺手 2099": "歐美",
}
