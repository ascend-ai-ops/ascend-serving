FROM python:3.11-slim
COPY fixture.py /fixture.py
COPY settlement.py /settlement.py
COPY proxy.py /proxy.py
USER 65532
CMD ["python3","-B","/fixture.py"]
