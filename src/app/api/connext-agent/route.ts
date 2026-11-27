import {z} from "zod";
import {Redis} from "@upstash/redis";
import {redisConnection} from "@/lib/redis";
import {api} from "@/lib/http";
import {ensure} from "@/lib/errors";
import {secret,validSignature,rateLimit} from "@/lib/security";
import {reportAgentHealth} from "@/modules/connext-health";
import {acceptConnext,drainConnext} from "@/modules/connext";
import {db} from "@/lib/db";
import {connextFeed} from "@/modules/connext-feed";
export const dynamic="force-dynamic";
export const maxDuration=30;
const base={sentAt:z.number().int(),agentId:z.literal("canteen-192-168-0-101")};
const schema=z.discriminatedUnion("action",[
 z.object({...base,action:z.literal("health"),health:z.enum(["ONLINE","LINE_STOPPED","NOTIFICATIONS_DENIED","UNKNOWN"])}).strict(),
 z.object({...base,action:z.literal("feed"),after:z.object({time:z.iso.datetime(),id:z.string().max(100)}).strict().optional(),tracked:z.array(z.string().min(1).max(100)).max(100)}).strict(),
 z.object({...base,action:z.literal("event"),text:z.string().min(1).max(2000)}).strict(),
]);
export const POST=api(async req=>{
 const body=await req.text();ensure(Buffer.byteLength(body,"utf8")<=8192,"BODY_TOO_LARGE",413);
 ensure(validSignature(body,req.headers.get("x-connext-signature"),secret("CONNEXT_REMOTE_AGENT_SECRET")),"INVALID_SIGNATURE",401);
 const data=schema.parse(JSON.parse(body));ensure(Math.abs(Date.now()-data.sentAt)<60000,"STALE_AGENT_REQUEST",409);
 await rateLimit(`remote-agent:${data.agentId}`,600,60);
 if(data.action==="feed")return connextFeed(data.after,data.tracked);
 const redis=new Redis(redisConnection());
 if(data.action==="health"){
  await redis.set("canteen:connext:remote-receiver",data.agentId,{nx:true});
  ensure(await redis.get("canteen:connext:remote-receiver")===data.agentId,"RECEIVER_NOT_ACTIVE",409);
  const health=await reportAgentHealth(data.health,data.sentAt);await drainConnext(25);
  return {alive:health.status==="ONLINE",lineAuth:"NOT_CHECKED",receiver:data.agentId};
 }
 ensure(await redis.get("canteen:connext:remote-receiver")===data.agentId,"RECEIVER_NOT_ACTIVE",409);
 const accepted=await acceptConnext(data.text);await drainConnext(25);
 const job=await db.connextJob.findUnique({where:{id:accepted.id},select:{status:true}});
 return {...accepted,jobStatus:job?.status??"PENDING"};
});
