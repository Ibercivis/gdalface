"""Including a template that is only installed on some hosts."""

from django import template
from django.template import TemplateDoesNotExist, loader
from django.utils.safestring import mark_safe

register = template.Library()  # pylint: disable=invalid-name


@register.simple_tag(takes_context=True)
def include_if_present(context, template_name):
    """Render `template_name`, or nothing at all where it is not installed.

    `frontend/templates/_google_analytics.html` is in `.gitignore`: it carries
    the site's own tracking snippet and lives on the host that serves the site.
    An `{% include %}` of it raises `TemplateDoesNotExist` everywhere else, so
    `/contact` and a challenge page answered 500 on any fresh clone and in CI.

    Only a missing template is tolerated. An error raised while rendering one
    that is there propagates as it did before, so a broken snippet is still a
    broken snippet.
    """
    try:
        found = loader.get_template(template_name)
    except TemplateDoesNotExist:
        return ""
    return mark_safe(found.render(context.flatten()))
