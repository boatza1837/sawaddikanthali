import "dotenv/config";
import {afterAll,beforeAll,describe,it,expect} from "vitest";
import {randomUUID} from "node:crypto";
import {db} from "../src/lib/db";
import {connextFeed} from "../src/modules/connext-feed";
const suite=process.env.RUN_DB_TESTS==="1"?describe:describe.skip;
suite("remote receiver feed in dedicated PostgreSQL",()=>{
 let ids:string[];let since:Date;let createdAt:Date;
 beforeAll(async()=>{
  const url=new URL(process.env.DATABASE_URL??"http://invalid");if(!["localhost","127.0.0.1"].includes(url.hostname)||url.pathname!=="/canteen_test")throw Error("Dedicated local test database required");
  const member=await db.user.create({data:{name:"Feed test member",email:`${randomUUID()}@example.test`,wallet:{create:{}}},include:{wallet:true}});
  ids=Array.from({length:111},()=>randomUUID()).sort();createdAt=new Date();since=new Date(createdAt.getTime()-1);
  await db.topupIntent.createMany({data:ids.map((id,i)=>({id,key:randomUUID(),walletId:member.wallet!.id,provider:"connext",amount:i<99?5001+i:4999-(i-99),requestedAmount:5000,createdAt,expiresAt:new Date(Date.now()+900000)}))});
 });
 afterAll(async()=>{await db.$disconnect()});
 it("paginates all 111 equal-timestamp records without gaps and excludes private fields",async()=>{
  let cursor={time:since.toISOString(),id:""};const seen=new Set<string>();
  for(let i=0;i<20;i++){const result=await connextFeed(cursor,[]);for(const row of result.created){if(ids.includes(row.id)){expect(row.member).toBe("Feed test member");expect(row).not.toHaveProperty("email");expect(row).not.toHaveProperty("wallet");expect(seen.has(row.id)).toBe(false);seen.add(row.id);}}cursor=result.cursor;if(!result.more)break;}
  expect(seen.size).toBe(111);
 });
 it("returns authoritative status for tracked items even after the creation cursor passed",async()=>{
  const result=await connextFeed({time:createdAt.toISOString(),id:ids.at(-1)!},[ids[0]]);
  expect(result.updates[0]).toMatchObject({id:ids[0],status:"PENDING",amount:5001,requestedAmount:5000});
  await expect(connextFeed({time:"not-a-date",id:""},[])).rejects.toThrow("INVALID_CURSOR");
 });
});
