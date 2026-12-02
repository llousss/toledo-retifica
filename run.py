import os

from app import create_app

app = create_app()

if __name__ == '__main__':
    app.run(debug=False, port=int(os.environ.get('PORTA', '5000')))
