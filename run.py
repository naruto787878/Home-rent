from app import create_app

app = create_app()

if __name__ == "__main__":
    # Dev server (use a proper WSGI in production)
    app.run(debug=True)
