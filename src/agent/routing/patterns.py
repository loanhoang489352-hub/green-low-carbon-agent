"""路由相关的领域关键词正则(状态机与路由器共用)。"""
import re

ENERGY = r'家庭节能|节能方案|节能规划|节水|节电|省电|电费|水费|燃气费|家里.*节能'
TRAVEL = r'路线|导航|怎么走|如何去|怎么去|从.+到|通勤|出行规划'
EXPLAIN = r'什么是|是什么|为什么|为何|原理|含义|怎么算|如何计算|怎么计算|有什么区别'
# 单条日常低碳小建议:「根据我的画像推荐一个最适合我的低碳行动」。
# 必须与能源规划(ENERGY/PLAN)和出行规划(TRAVEL)区分:它是"给我一条今天能做的
# 小行动",不是"给我一份完整家庭节能方案"。故只认"低碳/绿色/环保 + 行动/小事",
# 刻意不收"节能建议/节能计划"(那是家庭节能方案的调优话术)。
DAILY_ACTION = (
    r'(?:低碳|绿色|环保)(?:小)?(?:行动|小事|做法|行为|举动)'
    r'|(?:推荐|给|来|选|挑|找)(?:我)?(?:一(?:个|条|件)?.{0,12}?)?'
    r'(?:最适合我(?:的)?|适合我(?:的)?|今天|现在)?(?:低碳|绿色|环保)(?:小)?(?:建议|小妙招|小贴士)'
)
NEGATIVE_PLAN = r'(?:不需要|不要|不用|不想)(?:再|给我)?(?:做|制定|生成)?(?:家庭)?(?:节能|出行)?(?:方案|规划|计划)'
PLAN = r'制定|定制|帮我|规划|计划|怎么省|如何省|怎么节|如何节|建议|降低|减少|省点|太高|太贵|给出|设计|策略|(?:给我|来一份|出一份|要一份|想要|需要)(?:一个|一份)?(?:家庭)?(?:节能|节水|节电|节气)(?:方案|计划|建议)'
GREEN_KNOWLEDGE_TOPIC = (
    r'绿色|低碳|环保|环境保护|碳中和|碳达峰|碳排|碳足迹|碳交易|碳普惠|减排|温室气体|'
    r'节能|节电|节水|节气|省电|省水|省气|垃圾分类|回收|可再生能源|再生能源|清洁能源|'
    r'公交|地铁|骑行|步行|新能源汽车'
)
KNOWLEDGE_REQUEST = EXPLAIN + r'|什么叫|知识|科普|介绍|讲解|讲讲|讲一讲|解释|优缺点|好处|区别|定义|概念|想了解|想知道|想学习|几度|多少度|最省电|省电吗|费电吗|怎么调|怎么设|开几度|设几度'


def is_daily_action_request(text):
    """「给我一条今天就能做的低碳小行动」——单条建议,不是完整方案,也不是知识问答。

    判定为单一真源,状态机与路由器兜底共用(否则两处守卫会漂移)。
    """
    if not isinstance(text, str) or not re.search(DAILY_ACTION, text):
        return False
    # 显式要方案/计划的交给 energy/travel 规划(「制定低碳行动方案」是方案,不是一条建议)。
    if re.search(r'制定|定制|生成|规划|设计|方案|计划|路线|行程', text):
        return False
    # 疑问句多半在问概念(如"垃圾分类算绿色行为吗"),交给知识问答。
    if re.search(r'吗|是否|是不是|什么|为什么|区别|原理|含义', text):
        return False
    return domain_of(text) != 'travel'


def is_green_knowledge_query(text):
    """Recognize explicit green knowledge questions without starting a real plan."""
    if not isinstance(text, str):
        return False
    # Keep hypothetical and negative-plan messages on the existing control paths.
    if re.search(NEGATIVE_PLAN, text) or re.search(r'假如|假设|如果我家|如果有|二十四节气', text):
        return False
    # Unlike PLAN, "帮我" alone is not a planning signal: "帮我科普节电" is QA.
    if re.search(r'(?:制定|定制|生成|规划|设计|安排|做|给出|提供).{0,18}(?:方案|计划|路线|行程)', text):
        return False
    # "了解适合我家的节电方案" still requests a personalized plan, not general QA.
    if (re.search(r'本人画像|当前画像|我的(?:画像|情况|需求)|我家(?:的)?情况|适合我家', text)
            and re.search(r'方案|计划|路线|行程', text)):
        return False
    policy = bool(re.search(r'政策|补贴|碳普惠|环保规定', text) and
                  re.search(GREEN_KNOWLEDGE_TOPIC, text) and
                  re.search(r'本地|当地|最新|现行|目前|有哪些|有什么|查|了解|政策[？?。\s]*$', text))
    return policy or bool(re.search(GREEN_KNOWLEDGE_TOPIC, text) and re.search(KNOWLEDGE_REQUEST, text))


def is_location_question(text):
    """只有「我在哪」这类问句才算位置查询。

    光说「当前位置」「我的位置」是回答而不是提问:出行澄清问卷问「你从哪里出发」时,
    用户回「当前位置」,若当成位置查询就会把问卷打断(2026-11-20 线上会话)。
    没有问词的短语交给下游按上下文判断(问卷答案 / 无问卷时的位置早返)。
    """
    return bool(re.fullmatch(r'\s*(?:请问|告诉我|帮我看看)?\s*(?:我(?:现在|当前|此刻)?在(?:哪里|哪儿|哪)|'
        r'我(?:的)?(?:当前|现在)?位置(?:在|是)?(?:哪里|哪儿|哪)|当前位置(?:在|是)?(?:哪里|哪儿|哪)|where am i)'
        r'[?？。！!\s]*', str(text or ''), re.I))


def knowledge_followup(text, state):
    """A short confirmation belongs to the immediately preceding knowledge offer."""
    if not re.fullmatch(r'\s*(?:需要|要|好的?|可以|请继续|继续|详细说说|展开说说)[吧。！!\s]*', str(text or '')):
        return None
    previous = state.get('last_decision') or {}
    if previous.get('domain') != 'general' or previous.get('act') not in ('explain', 'advise') or previous.get('intent') != 'knowledge_query':
        return None
    recent = state.get('recent') or []
    last = recent[-1] if recent else {}
    offered = (last.get('role') == 'assistant' and
        re.search(r'需要我|要不要我|希望我|(?:我可以|要我).{0,30}(?:帮|继续|详细)|需要.{0,40}[吗?？]', str(last.get('content') or '')))
    return 'continue' if offered else 'clarify'


def domain_of(text):
    if re.search(ENERGY, text):
        return 'energy'
    if re.search(TRAVEL, text):
        return 'travel'
    return 'general'


def planning_intent(domain):
    return 'energy_planning' if domain == 'energy' else 'travel_planning'
