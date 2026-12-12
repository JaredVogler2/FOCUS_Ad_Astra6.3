"""Safe WSGI entry point while the runtime host is pending."""


def application(environ, start_response):
    body = b'{"code":"HOST_UNAVAILABLE","schema_version":1,"status":"unavailable"}'
    start_response(
        "503 Service Unavailable",
        [
            ("Content-Type", "application/json"),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
        ],
    )
    return [body]


app = application
