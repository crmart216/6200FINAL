FROM node:22-alpine AS web
WORKDIR /web
COPY Inspector/web/package*.json ./
RUN npm ci
COPY Inspector/web/ ./
RUN npm run build

FROM nginx:stable-alpine
COPY Inspector/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=web /web/dist /usr/share/nginx/html
EXPOSE 8767
