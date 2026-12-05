import json
import subprocess
from pathlib import Path

BASE = Path("/Users/leeseungjun/coding/모션그래픽실습/shiji-longform")

# Full 8-10 minute expanded documentary scripts (energetic Shorts-style Korean cadence)
EPISODES = {
    "ep01-hanshin": [
        {
            "id": "ch00_hook",
            "title": "00:00 뒤에는 강, 앞에는 20만 대군",
            "ko": (
                "기원전 204년, 조나라의 험준한 협곡 정형구. "
                "한나라 장군 한신은 전 세계 전쟁사에서도 손꼽히는 미친 진형을 펼칩니다. "
                "앞에는 20만 조나라 정예 대군, 그리고 등 뒤에는 도망칠 곳 한 뼘 없는 차가운 강물. "
                "병법의 교과서 손자병법에는 이렇게 적혀 있습니다. "
                "산을 등지고 물을 앞에 두어라. 강을 등지고 진을 치는 것은 자살 행위다. "
                "성벽 위에서 이를 내려다보던 조나라 장수들은 배를 잡고 비웃었습니다. "
                "한신이 명장이라더니, 병법의 기본도 모르는 애송이로구나. "
                "하지만 그날 해가 지기도 전에, 20만 대군은 단 하루 만에 흔적도 없이 무너졌습니다. "
                "조나라의 총사령관은 목이 베였고, 조나라 왕은 포로로 잡혔습니다. "
                "단 한 번의 전투로 천하의 판도를 뒤집어 버린 남자, 한신. "
                "그런데 놀라운 사실이 하나 있습니다. "
                "이 천재 대장군은 불과 몇 년 전까지만 해도, 시골 시장 바닥에서 동네 불량배의 가랑이 밑을 기어가던 이름 없는 거지 청년이었습니다. "
                "도대체 무엇이 그를 천하 무적의 전쟁 신으로 만들었고, 왜 그는 끝내 자신이 세운 제국의 손에 비참하게 죽어야 했을까요? "
                "오늘 사마천의 사기 회음후열전을 처음부터 끝까지 낱낱이 파헤쳐 봅니다."
            ),
            "en_lines": [
                "204 BC, at the narrow mountain pass of Jingxing in the state of Zhao.",
                "Han general Han Xin deploys one of the wildest formations in military history.",
                "Ahead: 200,000 elite Zhao troops. Directly behind: freezing river water with zero escape.",
                "Sun Tzu's Art of War warns: keep mountains at your back and water in front — backing onto a river is suicide.",
                "From the fortress walls, Zhao commanders laughed: 'He doesn't even know the basics of war.'",
                "Yet before sunset, those 200,000 soldiers were utterly shattered in a single day.",
                "The Zhao commander was beheaded, and their king taken prisoner.",
                "Yet only a few years earlier, this military genius was a penniless nobody crawling beneath a thug's legs in a dusty market.",
                "What forged him into an undefeated god of war — and why was he executed by the very empire he built?",
                "Today, we trace Sima Qian's complete Biography of the Marquis of Huaiyin."
            ],
        },
        {
            "id": "ch01_gwaha",
            "title": "01:15 굴욕의 날 — 불량배의 가랑이 밑을 기다 (과하지욕)",
            "ko": (
                "한신의 젊은 시절은 처참 그 자체였습니다. "
                "고향 회음에서 그에게는 집도, 땅도, 벼슬도 없었습니다. "
                "장사를 할 밑천도 없고, 농사를 지을 의지도 없었죠. "
                "매일 남의 집을 전전하며 밥을 얻어먹다 보니, 동네 사람들 모두가 그를 귀찮아하고 무시했습니다. "
                "심지어 어머니가 돌아가셨을 때도 장례 치를 돈이 없어 겨우 땅만 파서 묻었는데, "
                "그 와중에도 묘터만큼은 훗날 만 가구가 들어설 넓고 높은 언덕을 골랐다고 합니다. "
                "당장 먹을 밥 한 끼가 없으면서도, 가슴속에는 천하를 품고 있었던 겁니다. "
                "그가 굶주려 강가에서 낚시를 하고 있을 때, 빨래하던 한 노파가 딱하게 여겨 수십 일 동안 밥을 나눠 주었습니다. "
                "한신이 훗날 반드시 크게 갚겠다고 하자, 노파는 화를 내며 말했습니다. "
                "사내대장부가 제 밥벌이도 못해서 불쌍해 밥을 준 것이지, 내가 보답을 바랐겠느냐. "
                "그리고 얼마 뒤, 한신의 인생을 바꾼 그 유명한 사건이 벌어집니다. "
                "회음 시장 한복판. 키가 크고 늘 긴 칼을 차고 다니던 한신을 동네 불량배가 가로막았습니다. "
                "너는 덩치만 크고 칼을 차고 다니지만 속은 겁쟁이일 뿐이지. "
                "죽을 각오가 있다면 그 칼로 나를 찔러라. 그럴 용기가 없다면 내 가랑이 밑으로 기어가라. "
                "시장 사람들이 순식간에 몰려들어 손가락질하며 웃었습니다. "
                "한신은 불량배를 몇 초 동안 조용히 노려보았습니다. "
                "손은 칼자루 근처로 가지 않았습니다. "
                "그리고 그는 아무 말 없이 흙바닥에 엎드려, 수많은 구경꾼이 보는 앞에서 불량배의 가랑이 밑을 천천히 기어 나갔습니다. "
                "온 시장이 폭소로 뒤집어졌습니다. 사람들은 그를 회음 최고의 겁쟁이라고 불렀습니다. "
                "하지만 사마천은 훗날 이렇게 기록했습니다. "
                "한신이 칼을 뽑지 않은 것은 두려워서가 아니었다. 저 하찮은 불량배를 베고 살인죄로 목숨을 버리기엔, 자신이 가야 할 길이 너무 컸기 때문이다. "
                "진짜 큰 뜻을 품은 사람은, 이길 가치가 없는 싸움에서 절대 칼을 뽑지 않습니다."
            ),
            "en_lines": [
                "Han Xin's youth in Huaiyin was miserable — no home, no land, no rank.",
                "Too poor to bury his mother properly, he still chose a vast hilltop grave site fit for ten thousand households.",
                "Even while starving, his ambition spanned the entire realm.",
                "An old washerwoman fed him by the river for weeks; when he promised to repay her, she scolded him for being a grown man who couldn't feed himself.",
                "Soon after came the moment that defined him: in the crowded marketplace, a local thug blocked his way.",
                "'You're big and carry a sword, yet you're a coward inside. Stab me if you dare — or crawl between my legs.'",
                "The market erupted in laughter as Han Xin stared at him in silence.",
                "His hand never touched his hilt. Slowly, he dropped to the dirt and crawled beneath the thug's legs.",
                "Everyone called him the biggest coward in Huaiyin.",
                "Yet Sima Qian noted: he wasn't afraid — he refused to throw away his destiny over a meaningless street brawl."
            ],
        },
        {
            "id": "ch02_soha",
            "title": "03:05 밤길에 천재를 붙잡다 — 소하월하추한신",
            "ko": (
                "진나라가 무너지고 천하가 대혼란에 빠지자, 한신은 마침내 칼을 들고 전장으로 향합니다. "
                "그가 처음 찾아간 사람은 당시 최강의 패왕, 항우였습니다. "
                "하지만 항우 진영에서 한신에게 주어진 자리는 창을 들고 문 앞을 지키는 하급 경비병에 불과했습니다. "
                "한신은 여러 차례 항우에게 기막힌 전략을 올렸지만, 귀족 출신에 자존심이 강했던 항우는 이름 없는 떠돌이의 말을 단 한 번도 귀담아듣지 않았습니다. "
                "결국 한신은 항우를 떠나, 서쪽 한중 땅으로 쫓겨나 있던 유방에게로 넘어갑니다. "
                "하지만 유방 진영에서도 상황은 똑같았습니다. "
                "군량 창고를 관리하는 작은 벼슬을 받았을 뿐, 심지어 법에 걸려 참수당할 뻔한 위기까지 겪습니다. "
                "처형 직전 하늘을 보며 한신이 외쳤습니다. "
                "한왕께서는 천하를 얻고 싶지 않으신가? 어찌하여 장사를 베려 하십니까! "
                "그의 기개에 놀란 하후영이 목숨을 구해 주었고, 곧 유방의 오른팔인 승상 소하가 한신과 깊은 대화를 나누게 됩니다. "
                "소하는 단번에 깨달았습니다. 이 청년은 평범한 장수가 아니라, 천하의 판을 바꿀 천재라는 것을. "
                "하지만 유방은 여전히 한신을 중용하지 않았습니다. "
                "결국 절망한 한신은 어느 달밤, 말에 올라타 한나라 진영을 몰래 떠나 버립니다. "
                "그 소식을 들은 소하는 유방에게 보고할 시간조차 아까워, 곧장 말을 몰아 밤새 달빛 아래 한신을 쫓아갔습니다. "
                "다음 날, 소하마저 도망쳤다는 소식에 유방은 분노로 얼굴이 하얗게 질렸습니다. "
                "이틀 뒤 땀범벅이 되어 돌아온 소하에게 유방이 소리쳤습니다. "
                "장수 수십 명이 도망쳤을 땐 가만히 있더니, 왜 한신 하나를 쫓아갔소? "
                "소하가 단호하게 대답합니다. "
                "다른 장수들은 얼마든지 다시 구할 수 있습니다. 하지만 한신은 천하에 둘도 없는 국사무쌍입니다. "
                "대왕께서 평생 한중 구석에서만 왕 노릇을 하시려면 한신이 필요 없지만, 천하를 다투실 뜻이 있다면 반드시 그를 대장군으로 삼으셔야 합니다. "
                "마침내 유방은 목욕재계하고 거대한 단을 쌓아, 모든 장수들이 보는 앞에서 거지 출신 청년 한신을 한나라 총사령관 대장군에 임명합니다. "
                "그날 단 위에 오른 한신은 단 몇 마디로 항우의 약점을 꿰뚫고, 중원을 탈환할 완벽한 청사진을 펼쳐 보였습니다. "
                "유방은 탄식했습니다. 내가 한신을 너무 늦게 만났구나."
            ),
            "en_lines": [
                "When the Qin Empire collapsed, Han Xin finally drew his sword and joined the warlord Xiang Yu.",
                "Yet Xiang Yu dismissed his strategies and kept him as a lowly gate guard.",
                "Defected to Liu Bang of Han, Han Xin was again ignored — and nearly executed for a minor infraction.",
                "Only Chief Minister Xiao He recognized his brilliance after a single deep conversation.",
                "When a disillusioned Han Xin finally rode off into the night, Xiao He didn't even wait to tell the king — he galloped under the full moon to bring him back.",
                "Furious, Liu Bang asked why he chased a nobody when dozens of officers had deserted.",
                "'Other generals can be replaced,' Xiao He answered. 'Han Xin is peerless under heaven — Guoshi Wushuang.'",
                "'If you want to contest the entire empire, only Han Xin can lead your armies.'",
                "Liu Bang built a grand ceremonial altar and named the former beggar Supreme General of Han.",
                "In minutes, Han Xin laid out the exact blueprint that would bring down Xiang Yu."
            ],
        },
        {
            "id": "ch03_baesujin",
            "title": "05:00 병법의 금기를 깨다 — 정형 전투와 배수진",
            "ko": (
                "대장군이 된 한신의 진격은 폭풍 같았습니다. "
                "관중을 되찾고, 위나라를 격파하고, 대나라를 무너뜨린 뒤 마침내 기원전 204년, 20만 대군이 버티고 있는 조나라 정형구 앞에 도착합니다. "
                "당시 한신이 가진 병력은 겨우 3만 명. 그것도 대부분 방금 징집된 신병들이었습니다. "
                "정면으로 부딪히면 100퍼센트 전멸하는 싸움. "
                "여기서 한신은 전쟁사에 영원히 남을 5단계 함정을 설계합니다. "
                "1단계, 야간 매복. 한신은 전투 전날 밤, 가장 발 빠른 기병 2천 명에게 한나라의 붉은 깃발을 하나씩 들려 조나라 성 뒤편 산속에 몰래 숨겼습니다. "
                "그리고 명령합니다. 조나라 군대가 우리를 쫓아 성을 비우는 순간, 즉시 빈 성으로 들어가 조나라 깃발을 모두 뽑고 한나라 붉은 깃발을 꽂아라. "
                "2단계, 배수진. 새벽이 되자 한신은 선봉 1만 명을 이끌고 강을 등진 채 진을 쳤습니다. "
                "조나라 총사령관 진여는 성 위에서 이를 보고 폭소를 터뜨렸습니다. "
                "3단계, 적군 유인. 한신이 직접 대장기를 앞세워 공격하는 척하다가, 곧바로 깃발과 북을 내던지고 강변 진지로 도망쳤습니다. "
                "승리를 확신한 조나라 20만 대군은 성문을 활짝 열고 전원 쏟아져 나와 한신을 추격했습니다. "
                "4단계, 결사 항전과 빈 성 기습. 강변에 몰린 한나라 병사들은 뒤로 물러서면 물에 빠져 죽는 상황. "
                "살기 위해 미친 듯이 칼을 휘두르며 20만 대군을 필사적으로 막아냅니다. "
                "바로 그 순간, 산 뒤에 숨어 있던 2천 명의 한나라 기병이 텅 빈 조나라 성으로 돌진해 성벽 가득 2천 개의 붉은 깃발을 꽂아 버렸습니다. "
                "5단계, 20만 대군의 붕괴. 싸우다 지쳐 성으로 돌아가려던 조나라 병사들이 뒤를 돌아본 순간, 자기들의 성벽이 온통 한나라 붉은 깃발로 뒤덮여 있는 것을 보고 얼어붙었습니다. "
                "한나라가 이미 우리 왕을 사로잡았다! "
                "공포에 휩싸인 20만 대군은 무기를 내던지고 흩어졌고, 앞뒤에서 협공을 당하며 단 하루 만에 완전히 붕괴했습니다. "
                "전투가 끝난 뒤 부하 장수들이 물었습니다. 도대체 병법에도 없는 배수진을 왜 치셨습니까? "
                "한신이 웃으며 대답했습니다. "
                "손자병법에 분명히 적혀 있소. 죽을 땅에 던져 놓아야 비로소 살고, 망할 곳에 빠뜨려야 비로소 살아남는다고. "
                "급히 모은 신병들에게 도망칠 길을 열어 두었으면 첫 충돌에 모두 흩어졌을 것이오. 그래서 퇴로를 끊고 모두가 목숨 걸고 싸우게 만든 것이오."
            ),
            "en_lines": [
                "In 204 BC, Han Xin reached Jingxing Pass with just 30,000 mostly raw recruits against 200,000 Zhao veterans.",
                "A frontal clash meant certain annihilation — so he engineered a five-step trap.",
                "Step one: under cover of night, 2,000 light cavalry hid behind the mountain carrying rolled crimson Han banners.",
                "Step two: at dawn, 10,000 Han troops formed up with their backs directly against the freezing river.",
                "Step three: Han Xin feigned a reckless charge, then dropped his drums and banners to lure the entire Zhao garrison out of their fortress.",
                "Step four: trapped with nowhere to flee, the Han soldiers fought like demons — while the hidden cavalry stormed the empty Zhao walls and raised 2,000 red flags.",
                "Step five: looking back at a fortress glowing red with enemy banners, panic tore through the 200,000-man army.",
                "Caught in a pincer from front and rear, Zhao's might shattered in a single afternoon.",
                "Later, Han Xin explained to his baffled officers: 'Sun Tzu himself wrote — place soldiers on deadly ground, and only then will they survive.'",
                "'Give raw recruits an escape route, and they flee; cut off every exit, and they fight for their lives.'"
            ],
        },
        {
            "id": "ch04_tosagupaeng",
            "title": "07:10 토사구팽 — 너무 완벽했던 천재의 비극",
            "ko": (
                "정형 전투 이후 한신은 단 한 번도 패배하지 않았습니다. "
                "연나라를 항복시키고, 막강한 제나라를 평정했으며, 마침내 기원전 202년 해하 전투에서 사면초가 포위망으로 천하 최강 항우를 끝장냈습니다. "
                "유방이 한나라 초대 황제 고조에 오를 수 있었던 것은, 사실상 한신이 천하를 떠받쳐 바친 덕분이었습니다. "
                "하지만 전쟁이 끝난 순간, 한신의 비극이 시작됩니다. "
                "싸울 적이 사라진 제국에서, 단 한 번도 패배한 적 없는 대장군은 황제에게 가장 위험한 존재가 되었습니다. "
                "유방은 제왕이었던 한신의 군대를 기습적으로 빼앗아 초왕으로 옮겼고, 얼마 뒤에는 모반 혐의를 씌워 체포한 뒤 한낱 회음후로 강등시켜 수도 장안에 가두어 두었습니다. "
                "어느 날 유방이 한신과 대화하며 물었습니다. 나는 몇 만의 군사를 지휘할 수 있겠소? "
                "한신이 대답했습니다. 폐하께서는 10만 명 정도입니다. "
                "그렇다면 그대는 몇 만이나 지휘할 수 있소? "
                "한신이 웃으며 말했습니다. 신은 다다익선, 많으면 많을수록 좋습니다. "
                "황제가 정색하며 되묻습니다. 그렇다면 어째서 나에게 잡혀 있소? "
                "폐하께서는 병사를 부리는 재주는 부족하시나, 장수를 부리는 재주가 뛰어나시기 때문입니다. "
                "하지만 그 솔직함은 권력자의 의심을 더 키울 뿐이었습니다. "
                "결국 기원전 196년, 유방이 원정을 떠난 사이 황후 여후는 한신을 없애기로 결심합니다. "
                "그리고 그 함정의 미끼로 나선 인물은 다름 아닌, 달밤에 한신을 쫓아가 대장군으로 만들었던 소하였습니다. "
                "소하의 말을 믿고 아무 의심 없이 장락궁으로 들어간 한신은 그 자리에서 무사들에게 붙잡혀 결박당합니다. "
                "처형 직전, 한신은 피를 토하듯 마지막 한 마디를 남겼습니다. "
                "교활한 토끼가 죽으면 잘 달리던 사냥개도 삶아 먹히고, 높이 날던 새가 사라지면 좋은 활도 창고에 처박힌다더니. "
                "천하가 이미 평정되었으니, 나 역시 삶아 먹힐 때가 되었구나. "
                "중국 역사상 가장 완벽했던 전술가 한신은 그렇게 전장이 아닌, 어두운 궁궐 종실 바닥에서 쓸쓸히 생을 마감했습니다."
            ),
            "en_lines": [
                "After Jingxing, Han Xin never lost a single battle — conquering Qi and crushing Xiang Yu at Gaixia.",
                "Liu Bang became Emperor Gaozu of Han largely because Han Xin handed him the empire.",
                "Yet the moment peace arrived, an undefeated genius became the emperor's greatest nightmare.",
                "Stripped of his army and demoted to Marquis of Huaiyin, Han Xin was kept under quiet house arrest in the capital.",
                "When asked how many troops he could command, Han Xin famously replied: 'The more, the better — Dada Yishan.'",
                "In 196 BC, while the emperor was away, Empress Lü decided to eliminate him — using Xiao He, the very man who had discovered him, as bait.",
                "Trusting his old mentor, Han Xin walked unarmed into Changle Palace and straight into an ambush.",
                "Before the blade fell, he uttered the immortal lament: 'When the cunning hare dies, the hunting hound is boiled.'",
                "'Now that the realm is at peace, my turn in the pot has come.'",
                "China's most brilliant tactician died not on a battlefield, but in the dark shadows of a palace hall."
            ],
        },
        {
            "id": "ch05_outro",
            "title": "09:15 사마천이 남긴 마지막 문장",
            "ko": (
                "사마천은 회음후열전의 맨 마지막에 이렇게 적었습니다. "
                "한신이 도리를 배우고 겸손하여 자신의 공을 뽐내지 않았다면, 그의 이름은 주공과 태공에 버금갔을 것이다. "
                "시장 바닥의 굴욕을 견뎌 내고 20만 대군의 마음까지 읽었던 천재. "
                "그러나 그가 끝내 읽지 못한 단 하나는 적의 진영이 아니라, 승리가 끝난 뒤 변해 버린 권력의 마음이었습니다. "
                "만약 여러분이 한신이었다면, 전쟁이 끝난 뒤 어떤 선택을 하셨을까요? 댓글로 생각을 남겨 주세요. "
                "다음 편에서는 사슴을 말이라 우기며 천 년 제국 진나라를 15년 만에 무너뜨린 네 남자의 이야기를 이어갑니다. "
                "구독과 알림 설정으로 다음 사기 파일을 만나보세요."
            ),
            "en_lines": [
                "At the close of his biography, Sima Qian wrote:",
                "'Had Han Xin practiced humility and not boasted of his merit, his legacy would have rivaled the Duke of Zhou.'",
                "He endured market humiliation and read the minds of 200,000 enemies — yet failed to read the heart of power after victory.",
                "If you had been Han Xin, what choice would you have made? Share your thoughts in the comments.",
                "Next episode: the four men who shattered the Qin Empire in just 15 years. Subscribe to Shiji Files for more."
            ],
        },
    ],
    "ep02-qin-fall": [
        {
            "id": "ch00_hook",
            "title": "00:00 천 년 제국이 15년 만에 무너진 진짜 이유",
            "ko": (
                "500년 동안 끝없이 피를 흘리던 춘추전국시대를 끝내고, 중국 역사상 최초의 통일 제국을 세운 진나라. "
                "진시황은 스스로를 최초의 황제, 시황제라 부르며 자신의 제국이 2세, 3세를 넘어 만 세대까지 영원히 이어질 거라 확신했습니다. "
                "만리장성을 쌓고, 문자와 도량형을 통일하고, 천하의 모든 무기를 녹여 12개의 거대한 청동상을 만들었죠. "
                "지구상 그 어떤 외적도 무너뜨릴 수 없을 것 같던 최강의 군사 제국. "
                "그런데 믿기 힘든 일이 벌어집니다. "
                "천 년을 갈 줄 알았던 진 제국은 통일 후 불과 15년 만에 잿더미가 되어 역사에서 사라졌습니다. "
                "도대체 왜였을까요? 강력한 외적이 쳐들어와서가 아니었습니다. "
                "제국을 세운 냉혹한 법의 설계자, 왕을 돈으로 산 천재 상인, 사슴을 말이라 우기며 진실을 죽인 환관, "
                "그리고 폭우 속에 발이 묶인 이름 없는 농부 한 명. "
                "오늘 사마천의 사기가 기록한 진 제국 흥망의 결정적 네 남자를 하나의 이야기로 연결해 보겠습니다."
            ),
            "en_lines": [
                "Ending 500 years of endless bloodshed, Qin forged China's very first unified empire.",
                "Qin Shi Huang declared himself the First Emperor, convinced his dynasty would last ten thousand generations.",
                "He built the Great Wall, unified writing and measures, and melted every weapon in the realm into twelve giant bronze statues.",
                "Yet this seemingly invincible superpower burned to ashes just 15 years after unification.",
                "Not by foreign invasion — but from within.",
                "A ruthless lawmaker, a merchant who bought a king, a eunuch who murdered truth, and a farmer trapped in the rain.",
                "Today, we connect the four decisive men in Sima Qian's Records who built and broke the Qin Empire."
            ],
        },
        {
            "id": "ch01_shangyang",
            "title": "01:15 1. 상앙 — 자신이 만든 법에 죽은 설계자 (작법자폐)",
            "ko": (
                "첫 번째 남자, 상앙입니다. "
                "원래 진나라는 서쪽 변방의 가난하고 낙후된 시골 나라에 불과했습니다. "
                "이 약소국을 천하 최강의 전쟁 기계로 개조한 인물이 바로 기원전 356년 변법을 단행한 법가 사상가 상앙입니다. "
                "상앙의 원칙은 단 하나였습니다. 신분과 혈통에 관계없이 오직 법과 공적만으로 상벌을 내린다. "
                "그는 백성들이 법을 믿게 하기 위해 수도 남문에 나무 기둥 하나를 세우고, 북문으로 옮기는 사람에게 금 50냥을 주겠다고 선언했습니다. "
                "반신반의하던 한 백성이 기둥을 옮기자 상앙은 즉시 금 50냥을 내주며, 국가의 약속은 단 한 번도 거짓이 없음을 증명했죠. "
                "이어서 그는 귀족의 특권을 모조리 박탈하고, 전장에서 적의 수급을 베어 오는 자에게만 벼슬과 땅을 주었습니다. "
                "심지어 태자가 법을 어기자, 태자 대신 태자의 스승 두 명에게 얼굴에 먹물을 새기고 코를 베는 극형을 내렸습니다. "
                "효과는 엄청났습니다. 진나라는 불과 20년 만에 최강의 부국강병을 이루었고, 결국 훗날 천하 통일의 발판을 마련했습니다. "
                "하지만 상앙의 법은 너무나 가혹했고, 그는 귀족들 모두의 원수가 되었습니다. "
                "자신을 지켜주던 효공이 죽고, 옛 태자가 혜문왕으로 즉위하자 즉시 상앙에게 반역 누명이 씌워집니다. "
                "밤중에 변장을 하고 국경으로 도망친 상앙은 작은 여관 문을 두드렸습니다. "
                "하룻밤만 재워 주시오. "
                "하지만 여관 주인은 고개를 저었습니다. "
                "상앙 공께서 만드신 법에 따라, 신분증이 없는 손님을 재우면 저도 함께 처형당합니다. "
                "그 순간 상앙은 하늘을 보며 깊은 탄식을 내뱉었습니다. "
                "아, 내가 만든 법의 폐단이 마침내 나 자신에게까지 미쳤구나. "
                "결국 붙잡힌 상앙은 다섯 대의 수레에 몸이 찢기는 거열형으로 최후를 맞았습니다. "
                "작법자폐. 진 제국을 세운 무자비한 법치는, 100년 뒤 제국 전체의 목을 조르는 부메랑이 되어 돌아옵니다."
            ),
            "en_lines": [
                "First: Shang Yang, the architect who turned backward frontier Qin into an unstoppable war machine in 356 BC.",
                "To prove the state kept its word, he offered 50 gold pieces simply to move a wooden pole from the south gate to the north — and paid immediately.",
                "He stripped nobles of hereditary privilege, rewarding only battlefield merit and enforcing merciless Legalist codes.",
                "When the crown prince broke the law, Shang Yang punished the prince's own tutors with facial branding and mutilation.",
                "Qin grew invincible — but Shang Yang made mortal enemies of the entire aristocracy.",
                "When his patron Duke Xiao died, the former prince took the throne and accused Shang Yang of treason.",
                "Fleeing in disguise at night, he begged a border innkeeper for shelter.",
                "'Under Lord Shang's own law,' the innkeeper refused, 'housing a guest without papers means execution.'",
                "Shang Yang sighed: 'The harshness of the law I forged has trapped me at last.'",
                "Captured and torn apart by five chariots, his ruthless legal system would one day strangle the entire empire."
            ],
        },
        {
            "id": "ch02_lubuwei",
            "title": "03:20 2. 여불위 — 왕을 사서 제국을 설계한 상인 (기화가거)",
            "ko": (
                "두 번째 남자, 대상인 여불위입니다. "
                "진나라가 최강국이 된 뒤, 이번에는 제국의 왕좌 자체를 하나의 투자 상품으로 본 남자가 나타납니다. "
                "어느 날 조나라 수도 한단에서 장사를 하던 여불위는, 남루한 차림으로 인질 생활을 하던 진나라 왕자 자초를 발견합니다. "
                "왕자라지만 서열도 낮고 아무도 관심을 두지 않던 버려진 인질이었죠. "
                "하지만 여불위의 눈은 번뜩였습니다. 저자는 기이한 보물이다. 사두면 반드시 큰 이익이 난다. 바로 기화가거였습니다. "
                "집으로 돌아온 여불위가 아버지에게 묻습니다. "
                "농사를 지으면 이익이 몇 배입니까? 열 배다. "
                "보석을 팔면 이익이 몇 배입니까? 백 배다. "
                "그럼 나라의 왕을 세우면 이익이 몇 배입니까? 그건 셀 수조차 없지. "
                "그날부터 여불위는 전 재산을 털어 아무도 거들떠보지 않던 자초에게 올인합니다. "
                "자초를 화려하게 꾸며 명사들과 교류하게 하고, 진나라 태자의 총애를 받던 화양부인에게 막대한 보물을 바쳐 자초를 양자로 삼게 만들었습니다. "
                "마침내 자초는 기적처럼 진나라 왕위에 올랐고, 여불위는 일개 상인에서 제국 최고의 권력자 승상이 됩니다. "
                "그리고 자초의 뒤를 이어 왕위에 오른 어린 소년이 바로, 훗날 천하를 통일하는 진시황 영정이었습니다. "
                "여불위는 어린 진시황 대신 국정을 이끌며 천하의 학자 3천 명을 모아 여씨춘추를 편찬할 만큼 절대 권력을 누렸습니다. "
                "하지만 권력 투자에는 치명적인 끝이 있었습니다. "
                "성인이 된 진시황은 자신을 어린아이 취급하며 권력을 쥔 여불위를 더 이상 용납하지 않았습니다. "
                "결국 스캔들에 휘말려 승상에서 쫓겨난 여불위는 진시황이 보낸 차가운 편지 한 통을 받습니다. "
                "그대가 진나라에 무슨 공이 있어 이토록 많은 봉읍을 누리는가. 가족을 이끌고 변방 촉 땅으로 떠나라. "
                "모든 것을 잃고 죽음의 위협을 직감한 여불위는 결국 스스로 독주를 마시고 생을 마감합니다. "
                "왕을 사서 제국을 설계한 최고의 상인은, 자신이 키워 낸 황제의 손에 버림받았습니다."
            ),
            "en_lines": [
                "Second: Lü Buwei, the master merchant who saw the Qin throne itself as the ultimate investment.",
                "In the state of Zhao, he spotted Zichu — a forgotten, impoverished Qin prince held hostage.",
                "'A rare treasure worth hoarding,' Lü Buwei whispered: Qihua Keju.",
                "He asked his father: 'Farming returns tenfold, jewels a hundredfold — what is the return on installing a king?' 'Countless.'",
                "Staking his entire fortune, Lü Buwei bribed the Qin court until Zichu was adopted as heir and miraculously crowned king.",
                "The merchant became Chancellor, and Zichu's young son grew up to become Qin Shi Huang, the First Emperor.",
                "Yet every political investment carries a fatal expiry date.",
                "Once grown, Qin Shi Huang refused to share power with his former mentor.",
                "Stripped of office and banished to the remote frontier, Lü Buwei drank poison and ended his own life.",
                "The merchant who bought an empire was discarded by the emperor he created."
            ],
        },
        {
            "id": "ch03_zhaogao",
            "title": "05:30 3. 조고 — 사슴을 말이라 우긴 환관 (지록위마)",
            "ko": (
                "세 번째 남자, 진 제국의 심장을 안에서부터 썩게 만든 환관 조고입니다. "
                "기원전 210년, 순행 중이던 진시황이 갑작스럽게 병으로 숨을 거둡니다. "
                "진시황은 원래 어질고 유능한 장남 부소에게 황위를 물려주라는 유서를 남겼습니다. "
                "하지만 권력욕에 눈이 먼 조고는 승상 이사를 협박해 황제의 유서를 조작합니다. "
                "장남 부소에게는 자결하라는 가짜 명령을 보내 죽이고, 대신 어리고 무능한 막내아들 호해를 2세 황제로 세웠습니다. "
                "곧이어 자신과 손잡았던 승상 이사마저 반역 누명을 씌워 처형한 조고는 이제 제국 최고의 실권자가 됩니다. "
                "그리고 기원전 207년, 역사상 가장 소름 돋는 권력 테스트를 벌입니다. "
                "조고는 수많은 신하들이 모인 조정 한복판에 사슴 한 마리를 끌고 와 2세 황제에게 바치며 말했습니다. "
                "폐하, 천하의 명마를 바치옵니다. "
                "황제가 어이없어 웃으며 대답했습니다. 승상, 농담이 지나치오. 사슴을 보고 말이라니. "
                "그러자 조고는 싸늘한 눈빛으로 좌우의 대신들을 천천히 둘러보았습니다. "
                "조정 안에는 숨 막히는 침묵이 흘렀습니다. "
                "조고의 보복이 두려웠던 신하들은 고개를 숙여 입을 다물거나, 떨리는 목소리로 말했습니다. "
                "분명 훌륭한 말이옵니다. "
                "반면 눈앞의 진실을 그대로 말하며 사슴입니다라고 답한 정직한 신하들은, 그날 이후 조고에 의해 하나도 빠짐없이 모조리 숙청당했습니다. "
                "지록위마. 권력이 진실을 꺾고, 아첨꾼만 살아남은 조정에서 황제는 바깥에서 반란군이 수도 코앞까지 쳐들어온 사실조차 보고받지 못했습니다. "
                "진실이 사라진 제국은 이미 그날 사망 선고를 받은 것이나 다름없었습니다."
            ),
            "en_lines": [
                "Third: Zhao Gao, the eunuch who rotted the Qin Empire from its very core.",
                "When Qin Shi Huang died suddenly on tour in 210 BC, Zhao Gao forged the imperial will.",
                "He drove the capable eldest son Fusu to suicide and crowned the weak youngest son Huhai as Second Emperor.",
                "After purging his own co-conspirator, Chancellor Li Si, Zhao Gao staged history's most chilling loyalty test in 207 BC.",
                "He led a live spotted deer into the throne hall and presented it to the emperor: 'Your Majesty, a magnificent horse.'",
                "The emperor laughed: 'Chancellor, surely you jest — that is a deer.'",
                "Zhao Gao slowly scanned the silent rows of ministers.",
                "Terrified of his wrath, most bowed in silence or stammered: 'Indeed, it is a fine horse.'",
                "Every honest official who called it a deer was systematically arrested and executed.",
                "The moment power crushed truth, the empire's eyes and ears went blind — and its collapse was sealed."
            ],
        },
        {
            "id": "ch04_chensheng",
            "title": "07:35 4. 진승 — 제국을 끝낸 농부의 한 마디",
            "ko": (
                "그리고 네 번째 남자, 최강의 제국에 마지막 불씨를 던진 이름 없는 농부 진승입니다. "
                "기원전 209년 여름, 변방 수비대로 끌려가던 농부 900명이 대택향이라는 곳에서 쏟아지는 폭우를 만납니다. "
                "길은 완전히 끊겼고, 정해진 날짜까지 도착하는 것은 물리적으로 불가능했습니다. "
                "진승이 동료 오광에게 묻습니다. 지금 도망치면 어떻게 되지? 사형이다. "
                "그럼 기한에 늦어 도착하면 어떻게 되지? 진나라 법대로라면 이유 불문 전원 사형이다. "
                "상앙이 만들고 진시황이 밀어붙인 가혹한 법이, 900명의 죄 없는 농부에게 도망칠 구멍을 단 하나도 남기지 않은 것입니다. "
                "어차피 죽을 목숨이라면, 차라리 큰일을 벌이고 죽자. "
                "진승은 빗속에 떨고 있는 900명 앞에 올라서서, 중국 역사상 가장 뜨거운 외침을 터뜨립니다. "
                "왕후장상의 씨가 따로 있단 말인가! "
                "그 한 마디가 15년 동안 억눌려 있던 백성들의 분노에 불을 붙였습니다. "
                "쇠스랑과 대나무 창을 든 농민들의 반란은 불과 몇 달 만에 들불처럼 천하로 번져 나갔습니다. "
                "진승의 난 자체는 6개월 만에 진압되었지만, 그가 열어젖힌 반란의 물결 속에서 항우와 유방이 일어났고, "
                "불과 3년 뒤인 기원전 206년, 만 세대를 꿈꾸던 진 제국은 완전히 멸망했습니다."
            ),
            "en_lines": [
                "Fourth: Chen Sheng, the unnamed farmer who threw the final spark onto a powder-keg empire.",
                "In the summer of 209 BC, 900 conscripted peasants were trapped by torrential rain on their march to the frontier.",
                "Under Qin's unforgiving Legalist code, desertion meant death — and arriving late, even due to floods, also meant execution for all.",
                "Facing certain death either way, Chen Sheng climbed onto a wet boulder and shouted the cry that shook Chinese history:",
                "'Are kings, nobles, generals, and ministers born of a different seed?!'",
                "Armed with hoes and bamboo spears, their uprising ignited 15 years of pent-up fury across the land.",
                "Though Chen Sheng's own rebellion lasted only six months, it unleashed Xiang Yu and Liu Bang — ending the Qin Empire forever in 206 BC."
            ],
        },
        {
            "id": "ch05_outro",
            "title": "09:10 사마천이 본 제국 멸망의 법칙",
            "ko": (
                "돌이켜 보면 진 제국의 흥망은 하나의 완벽한 아이러니입니다. "
                "상앙이 만든 냉혹한 법이 제국을 세웠지만, 바로 그 가혹함이 진승의 반란을 불러왔습니다. "
                "여불위가 돈으로 사들인 왕좌는, 조고가 사슴을 말이라 부른 순간 스스로 진실을 잃고 무너졌습니다. "
                "사마천은 2천 년 전 우리에게 조용히 묻습니다. "
                "법이 사람을 지키지 못하고, 권력이 진실을 덮을 때, 어떤 거대한 제국도 15년을 버티지 못한다고. "
                "오늘 네 명의 남자 중 가장 인상 깊었던 인물은 누구였나요? 댓글로 알려 주세요. "
                "다음 편에서는 진 제국이 남긴 폐허 위에서 20만 대군을 단 하루 만에 무너뜨린 천재 장군, 한신의 이야기를 이어갑니다. "
                "구독과 좋아요로 다음 사기 파일을 함께해 주세요."
            ),
            "en_lines": [
                "Looking back, the rise and fall of Qin is a haunting irony.",
                "Shang Yang's unforgiving law built the empire — and that very cruelty provoked Chen Sheng's revolt.",
                "The throne Lü Buwei bought collapsed the instant Zhao Gao forced the court to call a deer a horse.",
                "Two thousand years ago, Sima Qian left a timeless warning: when law crushes humanity and power silences truth, no empire endures.",
                "Which of these four men left the strongest impression on you? Tell us in the comments.",
                "Next episode: Han Xin, the military genius who rose from these ruins. Subscribe to Shiji Files for more."
            ],
        },
    ],
}


def fmt_ts(sec: float) -> str:
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    ms = int(round((sec - int(sec)) * 1000))
    if ms == 1000:
        ms = 0
        s += 1
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def probe_duration(path: Path) -> float:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        text=True,
    ).strip()
    return float(out)


def main():
    for ep_name, chapters in EPISODES.items():
        ep_dir = BASE / ep_name
        audio_dir = ep_dir / "audio_full"
        audio_dir.mkdir(parents=True, exist_ok=True)

        durations = []
        srt_entries = []
        cursor = 0.0
        idx = 1

        for ch in chapters:
            mp3_path = audio_dir / f"{ch['id']}.mp3"
            if mp3_path.exists() and mp3_path.stat().st_size > 20000:
                print(f"[{ep_name}] Skipping existing {mp3_path.name}")
            else:
                print(f"[{ep_name}] Full TTS (Shorts cadence) -> {mp3_path.name}")
                for attempt in range(1, 4):
                    try:
                        subprocess.run(
                            [
                                "uvx",
                                "edge-tts",
                                "--voice",
                                "ko-KR-InJoonNeural",
                                "--rate=+6%",
                                "--pitch=+1Hz",
                                "--text",
                                ch["ko"],
                                "--write-media",
                                str(mp3_path),
                            ],
                            check=True,
                            timeout=60,
                        )
                        break
                    except Exception as e:
                        print(f"  retry {attempt} for {mp3_path.name}: {e}")
                        if attempt == 3:
                            raise
            dur = probe_duration(mp3_path)
            pad = 0.7
            durations.append({"id": ch["id"], "title": ch["title"], "audio_dur": dur, "pad": pad})

            lines = ch["en_lines"]
            total_chars = sum(len(l) for l in lines)
            line_cursor = cursor
            for l in lines:
                span = dur * (len(l) / total_chars)
                srt_entries.append((idx, line_cursor, line_cursor + span - 0.08, l))
                idx += 1
                line_cursor += span

            cursor += dur + pad

        (audio_dir / "durations.json").write_text(
            json.dumps({"total_sec": round(cursor, 2), "chapters": durations}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        srt_text = []
        for i, st, en, text in srt_entries:
            srt_text.append(f"{i}\n{fmt_ts(st)} --> {fmt_ts(en)}\n{text}\n")
        (ep_dir / "subtitles_en_full.srt").write_text("\n".join(srt_text), encoding="utf-8")
        print(f"[{ep_name}] Full TTS Done! Total duration: {cursor:.1f}s ({cursor/60:.1f} min, {len(srt_entries)} EN cues)")


if __name__ == "__main__":
    main()
