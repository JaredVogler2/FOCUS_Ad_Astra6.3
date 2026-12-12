"""FOCUS WSGI entry point."""

from focus.web.app import create_app, serve

app = create_app()
application = app

if __name__ == "__main__":
    serve(app)
