import argparse
import logging
from pathlib import Path

from waitress import serve
from app.storage import init, import_local
from app.server import app, check_origin, ORIGIN, PORT
from app import planfix


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--import-from', type=Path, help='QA folder containing Отчёты and regression')
    parser.add_argument('--import-only', action='store_true')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    init()
    if args.import_from:
        print("Added reports:", import_local(args.import_from))
    if args.import_only:
        return
    check_origin()
    planfix.start()
    print('Yourgood QA', ORIGIN, flush=True)
    serve(app, host='127.0.0.1', port=PORT, threads=3, max_request_body_size=65*1024*1024,
          inbuf_overflow=256*1024, outbuf_overflow=512*1024, outbuf_high_watermark=1024*1024,
          channel_timeout=90, connection_limit=48, clear_untrusted_proxy_headers=False)


if __name__ == '__main__':
    main()
