import re


MODEL_PATTERN = r"(?:framework[ -]*(?:laptop[ -]*)?|lap(?:top|otp)[ -]*)(12|13|16)\b"
PRO_PATTERN = r"\b13[ -]*pro\b"
RAM_PATTERN = r"\b(?:ram|memory|ddr[45]|lpcamm2|so[ -]?dimm)\b"
STORAGE_PATTERN = r"\b(?:ssd|nvme|pcie|storage|m\.2)\b"
BIOS_PATTERN = r"\bbios\b"
CONFIGURATION_INTENT = r"\b(?:buy|order|shop|choose|pick|download|flash|upgrade|install|replace|fit|fits|work|works|compatible|supported|supports|use|need|which|what|max(?:imum)?|gigabytes|gb|form factor|speed|generation)\b"
GUIDE_QUESTION = r"\b(?:how (?:many|long|much time)|what (?:time|step)|which step|where in (?:the|framework)|estimate for)\b"
UNKNOWN_PART = r"\b(?:that|this|the new|the)\s+(?:new\s+)?pro\s+(?:part|component)\b"
NAMED_PART = r"\b(?:battery|cover|keyboard|trackpad|touchpad|speaker|screen|display|hinge|bezel|fan|mainboard|motherboard|webcam|fingerprint|ram|memory|ssd|storage|wifi|wi-fi)\b"
UNCERTAIN_CPU = r"\b(?:maybe|not sure|not know|don['’]t know|might (?:be|have)|may have|probably|possibly|i think|either)\b"

PART_QUESTION = "Which Framework Laptop 13 Pro part are you trying to install?"
MODEL_QUESTION = "Which Framework laptop model and processor or mainboard generation do you have?"
PROCESSOR_QUESTIONS = {
    "laptop-12": "Does your Framework Laptop 12 have a 13th Gen Intel Core or an Intel Core Series 3 processor?",
    "laptop-13": "Which processor or mainboard generation is installed in your Framework Laptop 13?",
    "laptop-13-pro": "Does your Framework Laptop 13 Pro have Intel Core Ultra Series 3 or AMD Ryzen AI 300?",
    "laptop-16": "Does your Framework Laptop 16 have AMD Ryzen 7040 or AMD Ryzen AI 300?",
}
PROCESSOR_PATTERNS = {
    "intel_legacy": r"\b(?:11th|12th|13th)(?:[ -]*gen(?:eration)?)?\b",
    "intel_12_series3": r"\b(?:intel[ -]+)?core[ -]+series[ -]*3\b",
    "intel_ultra1": r"\b(?:intel[ -]+)?(?:core[ -]+)?ultra[ -]+series[ -]*1\b",
    "intel_ultra3": r"\b(?:intel[ -]+)?(?:core[ -]+)?ultra[ -]+series[ -]*3\b",
    "ryzen_7040": r"\b(?:amd[ -]+)?(?:ryzen[ -]+)?7040\b",
    "ryzen_ai300": r"\b(?:amd[ -]+)?(?:ryzen[ -]+)?ai[ -]*300\b",
}
FAMILY_PROCESSORS = {
    "laptop-12": {"intel_legacy", "intel_12_series3"},
    "laptop-13": {"intel_legacy", "intel_ultra1", "ryzen_7040", "ryzen_ai300"},
    "laptop-13-pro": {"intel_ultra3", "ryzen_ai300"},
    "laptop-16": {"ryzen_7040", "ryzen_ai300"},
}


def detect_laptop_models(question):
    text = question.casefold()
    models = {
        "laptop-13-pro" if match[1] == "13" and re.match(r"[ -]+pro\b", text[match.end():])
        else f"laptop-{match[1]}"
        for match in re.finditer(rf"\b{MODEL_PATTERN}", text)
    }
    if re.search(PRO_PATTERN, text):
        models.add("laptop-13-pro")
    return models


def configuration_question(question):
    text = question.casefold()
    _, _, clarification = text.partition("\nuser clarification: ")
    if re.search(UNKNOWN_PART, text) and not re.search(NAMED_PART, text):
        return PART_QUESTION
    if re.search(GUIDE_QUESTION, text) or not re.search(CONFIGURATION_INTENT, text):
        return None

    models = detect_laptop_models(clarification) or detect_laptop_models(question)
    family = next(iter(models)) if len(models) == 1 else None
    ram = re.search(RAM_PATTERN, text)
    storage = re.search(STORAGE_PATTERN, text)
    bios = re.search(BIOS_PATTERN, text) and re.search(
        r"\b(?:which|flash|download|file|package|compatible)\b", text,
    ) and not re.search(r"\bwhere should i look\b", text)
    needs_processor = (ram and family != "laptop-16") or bios or (
        storage and (family is None or family == "laptop-13-pro")
    )
    if not needs_processor:
        return None

    if bios and re.search(r"\b(?:share|same|separate|different)\b", text) and re.search(
        r"\b(?:versions?|variants?|generations?)\b", text,
    ):
        return None
    if ram and re.search(r"\b(?:above|faster than) (?:the )?supported speed\b", text):
        return None

    if family is None:
        return MODEL_QUESTION
    processor_text = clarification or text
    processors = {key for key, pattern in PROCESSOR_PATTERNS.items() if re.search(pattern, processor_text)}
    if processors == {"intel_ultra3"} and re.search(r"\bpro mainboard\b", text):
        return None
    if (
        len(processors) == 1
        and processors <= FAMILY_PROCESSORS[family]
        and not re.search(UNCERTAIN_CPU, processor_text)
    ):
        return None
    return PROCESSOR_QUESTIONS[family]


def question_with_clarification(question, history):
    if len(history) < 2:
        return question
    previous_user, previous_assistant = history[-2:]
    if previous_user["role"] != "user" or previous_assistant["role"] != "assistant":
        return question
    clarification = previous_assistant["content"]
    if clarification not in {PART_QUESTION, MODEL_QUESTION, *PROCESSOR_QUESTIONS.values()}:
        return question
    if len(question) > 160 or question.rstrip().endswith("?"):
        return question
    expected = NAMED_PART if clarification == PART_QUESTION else "|".join(PROCESSOR_PATTERNS.values())
    if not re.search(expected, question.casefold()):
        return question
    return f"{previous_user['content']}\nUser clarification: {question}"
