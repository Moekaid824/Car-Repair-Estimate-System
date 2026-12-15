"""Production WSGI server, loopback only. Use an HTTPS private reverse proxy for remote access."""
from waitress import serve
from app import app, init_db
if __name__=='__main__':
    init_db()
    serve(app,host='127.0.0.1',port=5000,threads=4)
