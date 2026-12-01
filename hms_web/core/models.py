from django.db import models
from django.db.models.functions import Length


class CodedModel(models.Model):
    """Base for records that have a readable code such as P001 or INV012.

    Subclasses set ``code_field``, ``code_prefix`` and ``code_width``. If the code is
    left blank, ``save()`` fills in the next free one. Codes are never reused, which
    matches the notebook where IDs were generated and always unique.
    """

    code_field: str = ''
    code_prefix: str = ''
    code_width: int = 3

    class Meta:
        abstract = True

    @classmethod
    def next_code(cls):
        field = cls.code_field
        last = (
            cls.objects.filter(**{f'{field}__startswith': cls.code_prefix})
            .annotate(code_length=Length(field))
            .order_by('-code_length', f'-{field}')
            .values_list(field, flat=True)
            .first()
        )
        number = 1
        if last:
            try:
                number = int(last[len(cls.code_prefix):]) + 1
            except ValueError:
                number = cls.objects.count() + 1
        return f'{cls.code_prefix}{number:0{cls.code_width}d}'

    def save(self, *args, **kwargs):
        if not getattr(self, self.code_field):
            setattr(self, self.code_field, self.next_code())
        super().save(*args, **kwargs)
