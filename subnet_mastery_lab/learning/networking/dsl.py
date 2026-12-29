"""A compact way to write module content and its question bank."""

MC, MULTI, CALC, DIAGRAM, PACKET, CONFIG, PREDICT, TROUBLE, PRACTICAL = (
    "Multiple choice", "Multiple response", "Calculated", "Diagram interpretation", "Packet interpretation",
    "Configuration analysis", "Predict the outcome", "Troubleshooting", "Practical configuration")


def mc(stem, right, wrong, why, kind=MC, exhibit="", scene=""):
    return {"type": kind, "widget": "one", "stem": stem, "answer": right, "wrong": list(wrong), "why": why,
            "exhibit": exhibit, "scene": scene}


def multi(stem, right, wrong, why, kind=MULTI, exhibit="", scene=""):
    return {"type": kind, "widget": "many", "stem": stem, "answer": list(right), "wrong": list(wrong), "why": why,
            "exhibit": exhibit, "scene": scene}


def num(stem, answer, why, kind=CALC, exhibit="", scene=""):
    return {"type": kind, "widget": "number", "stem": stem, "answer": str(answer), "why": why, "exhibit": exhibit,
            "scene": scene}


def vlans(stem, answer, why, kind=PRACTICAL, exhibit="", scene=""):
    return {"type": kind, "widget": "vlans", "stem": stem, "answer": answer, "why": why, "exhibit": exhibit,
            "scene": scene}


def reaches(stem, scene, source, why):
    """Who receives a broadcast: the answer is worked out by the simulator."""
    return {"type": PREDICT, "widget": "reach", "stem": stem, "scene": scene, "source": source, "why": why,
            "exhibit": ""}


def pings(stem, scene, source, target, why, kind=PREDICT):
    """Whether a ping succeeds: the answer is worked out by the simulator."""
    return {"type": kind, "widget": "ping", "stem": stem, "scene": scene, "source": source, "target": target,
            "why": why, "exhibit": ""}
