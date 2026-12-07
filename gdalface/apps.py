from django.apps import AppConfig


class GdalfaceConfig(AppConfig):
    """The project's own package, registered for its signal receivers."""

    name = 'gdalface'

    def ready(self):
        """Connect the receiver that starts a sign-in's clock."""
        import gdalface.session_lifetime  # pylint: disable=unused-import,import-outside-toplevel
