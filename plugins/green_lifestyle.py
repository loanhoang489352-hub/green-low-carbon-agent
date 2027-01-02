"""First-party calculations; authenticated uploads are handled by the energy router."""
from agent.skills.lifestyle import SKILLS
from agent.tools.bill_and_label_ocr import BillAndLabelOCRTool
from agent.tools.carbon_inclusive_ledger import CarbonInclusiveLedgerTool


def register(api):
    for cls in SKILLS:
        skill = cls()
        api.register_tool(skill.tools[0], category=skill.category, tags=[skill.name, "calculator"])
        api.register_skill(skill)
    api.register_tool(CarbonInclusiveLedgerTool(), category="carbon", tags=["ledger", "receipt"])
    api.register_tool(BillAndLabelOCRTool(), category="energy", tags=["bill", "label", "ocr"])
