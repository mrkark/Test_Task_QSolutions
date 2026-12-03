FROM python:3.11-slim

WORKDIR /app

ENV TZ=Europe/Moscow

RUN apt-get update && apt-get install -y --no-install-recommends \
    apache2 \
    apache2-dev \
    gcc \
    curl \
    ffmpeg \
    tzdata \
    && ln -snf /usr/share/zoneinfo/$TZ /etc/localtime \
    && echo $TZ > /etc/timezone \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

RUN mod_wsgi-express module-config > /etc/apache2/mods-available/wsgi.load \
    && a2enmod wsgi

COPY docker/apache.conf /etc/apache2/sites-available/000-default.conf

COPY . .

COPY docker/entrypoint.sh /entrypoint.sh
RUN sed -i 's/\r$//' /entrypoint.sh && chmod +x /entrypoint.sh

RUN mkdir -p /app/uploads \
    && chown -R www-data:www-data /app \
    && chmod -R 777 /app/uploads

EXPOSE 80

ENTRYPOINT ["/entrypoint.sh"]
CMD ["apache2ctl", "-D", "FOREGROUND"]
