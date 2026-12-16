import logging

from waitress import serve
from app.storage import init
from app.server import app, check_origin, ORIGIN, PORT
from app import planfix, follows, live


def main():
    logging.basicConfig(level=logging.INFO)
    init()
    check_origin()
    planfix.start()
    planfix.start_scheduler()
    follows.start_cleanup()
    live.start()
    print('Yourgood QA', ORIGIN, flush=True)
    serve(app, host='127.0.0.1', port=PORT, threads=3, max_request_body_size=65*1024*1024,
          inbuf_overflow=256*1024, outbuf_overflow=512*1024, outbuf_high_watermark=1024*1024,
          channel_timeout=90, connection_limit=48, clear_untrusted_proxy_headers=False)


if __name__ == '__main__':
    main()
