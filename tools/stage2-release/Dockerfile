FROM ghcr.io/lorexwar00/trade-x-stage1-20261226@sha256:eaf5edca85b4497615317398ade091e45df024492771952e27abc90eee1f4942
COPY release.py /opt/tx/release.py
WORKDIR /opt/tx
ENTRYPOINT ["/opt/tx/venv/bin/python","-I","-B","/opt/tx/release.py"]
CMD []
