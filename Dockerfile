FROM python:3.11-slim
COPY fixture.py /fixture.py
COPY settlement.py /settlement.py
COPY proxy.py /proxy.py
COPY ticket_sink.py ticket_client.py /
USER 65532
CMD ["python3","-B","/fixture.py"]
