from django import forms

from .services import question_generator as generator
from .services import subnet_engine as engine

DIFFICULTY_CHOICES = [(d, d.title()) for d in generator.DIFFICULTIES]
TYPE_CHOICES = [("weakest", "My weakest topic")] + [
    (key, label) for key, (_, label) in generator.QTYPES.items()
]


class AnswerForm(forms.Form):
    answer = forms.CharField(
        max_length=64,
        strip=True,
        label="Your answer",
        widget=forms.TextInput(
            attrs={"autocomplete": "off", "autocapitalize": "off", "spellcheck": "false", "autofocus": True}
        ),
        error_messages={"required": "Type an answer, or choose “I don't know”."},
    )


class PracticeSetupForm(forms.Form):
    qtype = forms.ChoiceField(choices=TYPE_CHOICES, label="Question type")
    difficulty = forms.ChoiceField(choices=DIFFICULTY_CHOICES)


class DifficultyForm(forms.Form):
    difficulty = forms.ChoiceField(choices=DIFFICULTY_CHOICES)


class SubnetForm(forms.Form):
    ip = forms.CharField(max_length=40)
    prefix = forms.CharField(max_length=4)

    def clean_ip(self):
        try:
            return engine.int_to_ip(engine.parse_ipv4(self.cleaned_data["ip"]))
        except engine.SubnetError as error:
            raise forms.ValidationError(str(error)) from None

    def clean_prefix(self):
        try:
            return engine.parse_prefix(self.cleaned_data["prefix"])
        except engine.SubnetError as error:
            raise forms.ValidationError(str(error)) from None
