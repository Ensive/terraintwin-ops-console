FROM node:22.23.3-alpine AS build
WORKDIR /work/apps/operator-ui
COPY apps/operator-ui/package*.json ./
RUN npm ci
COPY apps/operator-ui/ ./
COPY services/api/contracts/ /work/services/api/contracts/
RUN npm run build
FROM nginx:1.28.0-alpine
COPY deploy/default.conf /etc/nginx/conf.d/default.conf
COPY --from=build /work/apps/operator-ui/dist /usr/share/nginx/html
