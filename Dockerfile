FROM python:3.11-slim
COPY fixture.py /fixture.py
USER 65532
CMD ["python3","-B","/fixture.py"]
