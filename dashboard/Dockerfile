FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci --no-audit --no-fund
COPY . .
# Extra plugins sit beside the app as they do in the repo (../extra-plugins from dashboard/).
COPY --from=extra-plugins . /extra-plugins/
RUN npm run build

FROM nginx:1.29-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY nginx-locations.conf /etc/nginx/kms-locations.conf
COPY nginx-security.conf /etc/nginx/kms-security.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80 8081
