FROM postgres:17
COPY ./init/ /opt/database/migrations/
COPY ./migrate.sh /usr/local/bin/migrate-database
EXPOSE 5432

