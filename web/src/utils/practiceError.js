export function practiceError(e){
  const msg=e.response?.data?.detail;
  return typeof msg==='string'?msg:'无法确认数据库操作，请检查服务后重试。';
}
