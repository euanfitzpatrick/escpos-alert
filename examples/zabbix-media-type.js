var params = JSON.parse(value);
var request = new HttpRequest();

request.addHeader('Content-Type: application/json');
if (params.token) {
    request.addHeader('Authorization: Bearer ' + params.token);
}

var url = params.endpoint;
delete params.endpoint;
delete params.token;

var response = request.post(url, JSON.stringify(params));
if (request.getStatus() !== 200) {
    throw 'escpos-alert returned ' + request.getStatus() + ': ' + response;
}
return 'OK';
