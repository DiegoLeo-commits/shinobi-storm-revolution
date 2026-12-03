FROM golang:1.23-alpine AS build
WORKDIR /src
COPY go.mod go.sum* ./
RUN go mod download
COPY . .
RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/ego-server .
FROM alpine:3.20
RUN adduser -D -H -u 10001 ego
USER ego
COPY --from=build /out/ego-server /ego-server
EXPOSE 8080
ENV PORT=8080
CMD ["/ego-server"]
