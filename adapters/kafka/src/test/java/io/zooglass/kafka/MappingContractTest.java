package io.zooglass.kafka;

import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.Optional;
import java.util.Objects;
import org.apache.kafka.clients.consumer.ConsumerRecord;
import org.apache.kafka.clients.consumer.OffsetAndMetadata;

public final class MappingContractTest {
    private static final AdapterConfig CONFIG = new AdapterConfig("127.0.0.1:9092", "cluster", "group", "http://127.0.0.1:8080",
            "v1", "dedicated fixture", true, 10, 1000000, 1000, 10, List.of(new AdapterConfig.Topic(
            "orders", "AAAAAAAAAAAAAAAAAAAAAQ", "feed", "run", "reading", List.of(new AdapterConfig.Start(0, 0)),
            List.of(new AdapterConfig.RequiredField("view", "value")))));
    private static final OffsetAndMetadata NEXT = new OffsetAndMetadata(7, Optional.of(3), "");

    public static void main(String[] args) throws Exception {
        var input = InputMapping.translate(CONFIG, record(4,"item"," {\"amount\":9007199254740993} "), NEXT);
        equal(5L,input.publication().identity().publicationSequence());
        equal(7L,input.next().offset());equal(3,input.next().leaderEpoch());
        if(!input.publication().text().contains(" {\"amount\":9007199254740993} ")) throw new AssertionError("Payload changed");
        equal("item", input.required().getFirst().entityId());
        equal(input.recordDigest(),InputMapping.translate(CONFIG,record(4,"item"," {\"amount\":9007199254740993} "),NEXT).recordDigest());
        for(String payload:List.of("null","[]","{\"x\":1,\"x\":2}","{\"value\":1e999999}","{} {}")) invalid(()->InputMapping.translate(CONFIG,record(4,"item",payload),NEXT));
        for(String key:List.of("", " ", "x".repeat(129))) invalid(()->InputMapping.translate(CONFIG,record(4,key,"{}"),NEXT));
        invalid(()->InputMapping.translate(CONFIG,record(-1,"item","{}"),NEXT));
        invalid(()->InputMapping.translate(CONFIG,record(AdapterConfig.MAX_OFFSET+1,"item","{}"),NEXT));
        invalid(()->InputMapping.translate(CONFIG,record(4,"item",null),NEXT));
        invalid(()->InputMapping.translate(CONFIG,record(4,"item","{}"),new OffsetAndMetadata(4)));
        var headers=record(4,"item","{}"); headers.headers().add("id",new byte[]{1}).add("id",new byte[]{2});
        invalid(()->InputMapping.translate(CONFIG,headers,NEXT));
        var malformed=new ConsumerRecord<byte[],byte[]>("orders",0,4,new byte[]{(byte)0xff},new byte[]{'{','}'});
        invalid(()->InputMapping.translate(CONFIG,malformed,NEXT));
        var greatest=InputMapping.translate(CONFIG,record(AdapterConfig.MAX_OFFSET,"item","{}"),new OffsetAndMetadata(AdapterConfig.MAX_OFFSET+1));
        equal(9_007_199_254_740_991L,greatest.publication().identity().publicationSequence());
        String json=AdapterConfig.JSON.writeValueAsString(CONFIG);
        equal(CONFIG,AdapterConfig.JSON.readValue(json,AdapterConfig.class));
        invalid(()->AdapterConfig.JSON.readValue(json.replace("\"maxRecords\":10","\"maxRecords\":10.0"),AdapterConfig.class));
        invalid(()->AdapterConfig.JSON.readValue(json.replace("\"maxRecords\":10","\"maxRecords\":10,\"maxRecords\":1"),AdapterConfig.class));
        invalid(()->AdapterConfig.JSON.readValue(json.replace("\"mappingVersion\":","\"unknown\":1,\"mappingVersion\":"),AdapterConfig.class));
        for (String changed : List.of(
                json.replace("\"maxRecords\":10", "\"maxRecords\":\"10\""),
                json.replace("\"dedicatedTopicsSinceCreation\":true", "\"dedicatedTopicsSinceCreation\":\"true\""),
                json.replace("\"offset\":0", "\"offset\":\"0\""),
                json.replace("\"groupId\":\"group\"", "\"groupId\":4"),
                json.replace("\"partition\":0", "\"partition\":0,\"unknown\":1")))
            invalid(() -> AdapterConfig.JSON.readValue(changed, AdapterConfig.class));
        var badHeader = record(4,"item","{}");
        badHeader.headers().add(new org.apache.kafka.common.header.internals.RecordHeader(
                java.nio.ByteBuffer.wrap(new byte[]{(byte)0xff}), java.nio.ByteBuffer.wrap(new byte[]{1})));
        invalid(() -> InputMapping.translate(CONFIG,badHeader,NEXT));
        var replacementHeader = record(4,"item","{}"); replacementHeader.headers().add("\uFFFD",new byte[]{1});
        invalid(() -> InputMapping.translate(CONFIG,replacementHeader,NEXT));
        invalid(() -> Broker.checkRetained(new io.zooglass.kafka.journal.Journal.Position(0,null),-1,10));
        invalid(() -> Broker.checkRetained(new io.zooglass.kafka.journal.Journal.Position(0,null),0,9_007_199_254_740_992L));
        System.out.println("Kafka mapping contract passed");
    }
    private static ConsumerRecord<byte[],byte[]> record(long offset,String key,String value) {
        return new ConsumerRecord<>("orders",0,offset,key.getBytes(StandardCharsets.UTF_8),value==null?null:value.getBytes(StandardCharsets.UTF_8));
    }
    private static void equal(Object expected,Object actual) {if(!Objects.equals(expected,actual))throw new AssertionError(expected+" != "+actual);}
    interface Checked {void run() throws Exception;}
    private static void invalid(Checked call) throws Exception {
        try {call.run();} catch(IllegalStateException | IllegalArgumentException | java.nio.charset.CharacterCodingException | tools.jackson.core.JacksonException expected){return;}
        throw new AssertionError("Expected admission refusal");
    }
}
