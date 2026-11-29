"""Inspect local UDP packets without connecting to a D3-G."""

import argparse
import json
import socket


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=10020)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be 1–65535")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as receiver:
        receiver.bind(("127.0.0.1", args.port))
        print(f"Listening on 127.0.0.1:{args.port}. Ctrl+C to stop.", flush=True)
        try:
            while True:
                packet, addr = receiver.recvfrom(65535)
                try:
                    print(addr, json.loads(packet), flush=True)
                except (ValueError, UnicodeError) as error:
                    print(f"Invalid JSON from {addr}: {error}", flush=True)
        except KeyboardInterrupt:
            return


if __name__ == "__main__":
    main()
