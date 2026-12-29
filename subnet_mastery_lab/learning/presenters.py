"""Turn stored questions into template data, and handle answer submissions.

Expected answers enter the template context only once a question is closed.
"""

from .services import kinds
from .services import progress_tracker as tracker
from .services.visualization import subnet_data

EXAMPLE_ADDRESS_TYPES = ("hosts", "mask", "prefix", "host_bits", "total", "block_size", "fit_hosts")


def diagrams_for(q, ident):
    return [
        {"id": f"viz-{ident}" if n == 0 else f"viz-{ident}-{n + 1}", "data": subnet_data(ip, prefix)}
        for n, (ip, prefix) in enumerate(kinds.get(q.qtype).diagrams(q))
    ]


def _given_text(kind, attempt):
    """The submitted answer as one line, or None when it is shown as a table of parts."""
    response = attempt.response
    if not response:  # "I don't know", or a record from before puzzle types existed
        return attempt.last_answer or "I don't know"
    if kind.widget == "bits":
        return "".join("1" if response.get(f"b{p}") else "0" for p in (128, 64, 32, 16, 8, 4, 2, 1))
    if len(response) == 1:
        name, value = next(iter(response.items()))
        return kind.display(attempt, name, value)
    return None


def question_context(attempt, form=None):
    kind = kinds.get(attempt.qtype)
    if form is None:
        form = kind.build_form(attempt, initial=attempt.response or None)
    context = {
        "attempt": attempt,
        "prompt": kind.prompt(attempt),
        "widget": kind.widget,
        "form": form,
        **kind.context(attempt),
    }
    if kind.widget == "table":
        context["table"] = kind.table(attempt, form)
    if kind.widget == "ranges":
        context["range_options"] = list(zip(form["answer"], context["bars"]))

    if attempt.is_open:
        if attempt.submissions and len(attempt.response) > 1 and kind.widget != "bits":
            # Say which entries need another look, without saying what they should be.
            context["part_feedback"] = [
                (kind.part_label(attempt, name), ok)
                for name, ok in kind.check(attempt, attempt.response).items()
            ]
        return context

    given = _given_text(kind, attempt)
    if given is None:
        checked = kind.check(attempt, attempt.response)
        context["parts"] = [
            (kind.part_label(attempt, name), kind.display(attempt, name, attempt.response.get(name, "")),
             kind.display(attempt, name, value), checked[name])
            for name, value in kind.expected(attempt).items()
        ]
    context.update(
        reference_label=getattr(kind, "reference_label", None),
        bits=kind.solution_bits(attempt) if hasattr(kind, "solution_bits") else None,
        space_maps=kind.solution_map(attempt) if hasattr(kind, "solution_map") else None,
        notes=(kind.review_notes(attempt, attempt.response)
               if hasattr(kind, "review_notes") and attempt.response and not attempt.is_correct else None),
        given=given,
        answer_text=kind.answer_text(attempt),
        steps=kind.solution(attempt),
        diagrams=diagrams_for(attempt, attempt.pk),
        example_only=attempt.qtype in EXAMPLE_ADDRESS_TYPES,
    )
    return context


def handle_submission(request, attempt, allow_help):
    """Apply a POST to an open question. Returns an invalid form, or None."""
    if "dont_know" in request.POST or (allow_help and "solution" in request.POST):
        tracker.give_up(attempt.pk)
    elif allow_help and "hint" in request.POST:
        tracker.request_hint(attempt)
    else:
        kind = kinds.get(attempt.qtype)
        form = kind.build_form(attempt, data=request.POST)
        if form.is_valid() and kind.widget == "bits" and not any(form.cleaned_data.values()):
            form.add_error(None, "Set at least one bit, or choose “I don't know”.")
        if not form.is_valid():
            return form
        tracker.submit_answer(attempt.pk, form.cleaned_data, unsure="unsure" in request.POST)
    return None
