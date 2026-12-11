# VitaGuard dashboard: build with Vite, serve with nginx
FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
# Where the BROWSER reaches the backend. Use your Mac's IP to open the
# dashboard from other devices, e.g. http://192.168.29.99:8000/api/v1
ARG VITE_API_BASE_URL=http://localhost:8000/api/v1
ARG VITE_FACILITY_NAME="SJBIT Research Ward"
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL VITE_FACILITY_NAME=$VITE_FACILITY_NAME
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 80
