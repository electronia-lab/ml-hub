# Interface ML Hub : build de production servi par nginx, qui relaie /api vers le backend.
FROM docker.io/library/node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM docker.io/library/nginx:1.29-alpine
# modèle complété au démarrage par l'image nginx (adresse du DNS des conteneurs)
ENV NGINX_ENTRYPOINT_LOCAL_RESOLVERS=1 \
    NGINX_TRUSTED_PROXY=127.0.0.1/32 \
    NGINX_MAX_BODY=1g \
    NGINX_API_RATE=30r/s \
    NGINX_API_BURST=200 \
    NGINX_LOGIN_RATE=10r/m \
    NGINX_ACCESS_LOG=/dev/stdout
COPY nginx/default.conf.template /etc/nginx/templates/default.conf.template
COPY nginx/security-headers.conf /etc/nginx/snippets/security-headers.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
