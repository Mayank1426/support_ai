"""
SupportDeskAI - Application Entrypoint
--------------------------------------
Instantiates the application factory for production WSGI servers and Flask CLI.
"""

from app import create_app

app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=5000)
