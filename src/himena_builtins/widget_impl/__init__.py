"""Built-in widget plugins, implemented for each GUI backend.

Each module maps the GUI backends to the modules that implement the plugin in the
`__himena_backend_impl__` variable. When the plugin is installed, the module for the
backend of the application is imported. Plugins not implemented for the backend are
skipped.
"""
